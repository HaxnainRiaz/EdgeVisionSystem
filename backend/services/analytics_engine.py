"""
Shared analytics engine for zone-based object counting and tracking.

Used by video processing (offline) and live streams.
Wraps the ONNX detector and adds stateful zone-aware counting logic.
"""

import cv2
import numpy as np
import supervision as sv
from dataclasses import dataclass, field
from typing import List, Dict, Optional
from services.onnx_detector import get_detector, OnnxDetector
from services.distance_calibration import DistanceCalibrator
import time

# Stationary COCO classes eligible for persistent camera-local ID recovery after occlusion
STATIONARY_CLASS_IDS = {13, 24, 26, 28, 56, 57, 58, 59, 60, 62, 72}  # bench, backpack, handbag, suitcase, chair, couch, plant, bed, dining table, tv, fridge
# Safety-monitoring COCO classes supported by YOLO11n (note: firearms require a specialized custom model)
SAFETY_CLASS_IDS = {43, 76}  # knife, scissors
MONITORING_MODES = {
    "people_analytics": [0],
    "general_objects": [0, 1, 2, 3, 5, 7, 13, 24, 26, 28, 39, 56, 57, 60, 62, 63, 67, 72],
    "safety_monitoring": [0, 43, 76],
    "combined": None,  # All COCO classes
}


@dataclass
class AnalyticsResult:
    """Result from a single frame analysis."""
    boxes: list          # List of box dicts {id, x, y, w, h, class, conf, label, in_zone}
    total_count: int     # Total unique objects that have entered any zone
    zone_counts: dict    # {zone_id: count}
    resolution: dict     # {w, h}
    # New event fields for DuckDB/WS integration
    zone_events: list = field(default_factory=list)
    line_events: list = field(default_factory=list)
    track_events: list = field(default_factory=list)
    alerts: list = field(default_factory=list)
    queue_samples: list = field(default_factory=list)
    zone_occupancy: dict = field(default_factory=dict)
    object_distances: list = field(default_factory=list)  # [{id_a, id_b, label_a, label_b, gap_px, center_px, p1, p2}]
    queue_events: list = field(default_factory=list)      # [{event_type: queue_join|queue_leave, zone_id, track_id, detail, timestamp}]


@dataclass
class ParsedZone:
    """Pre-parsed zone polygon for efficient per-frame checking."""
    poly_rel: np.ndarray  # Relative points [0.0 - 1.0]
    color: tuple
    zone_id: str
    classes: list  # List of class IDs to filter (empty = all)
    zone_type: str = "polygon"  # 'polygon' or 'line'
    direction: str = "both"  # 'both', 'in', or 'out' (line zones only)
    capacity: int = 100 # Added for capacity alerts
    zone_role: str = "general"  # 'entrance', 'aisle', 'counter', 'queue', 'waiting_bench', 'restricted', 'shelf', 'ignored', 'general'
    min_dwell_seconds: float = 0.0  # Immediate zone enter logging unless explicitly set higher
    queue_alert_threshold: int = 5
    queue_alert_duration: float = 180.0
    zone_name: str = ""
    poly: Optional[np.ndarray] = None  # Absolute pixel coordinates calculated per frame


# Distinct BGR colors per object class for clear visual differentiation
CLASS_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "person": (80, 210, 80),       # Emerald green
    "cell phone": (255, 220, 0),   # Cyan
    "laptop": (255, 140, 40),      # Blue
    "tv": (220, 90, 220),          # Purple
    "keyboard": (200, 180, 60),    # Teal
    "mouse": (180, 200, 80),       # Light teal
    "remote": (210, 160, 100),     # Slate blue
    "chair": (40, 170, 255),       # Amber / orange
    "couch": (0, 130, 255),        # Deep orange
    "dining table": (80, 120, 220),# Warm brown-orange
    "bench": (60, 190, 230),       # Gold
    "backpack": (200, 60, 255),    # Magenta
    "handbag": (170, 50, 240),     # Pink-magenta
    "suitcase": (140, 40, 210),    # Deep violet
    "bottle": (0, 240, 240),       # Yellow
    "cup": (0, 210, 255),          # Warm yellow
    "book": (120, 220, 180),       # Mint
    "knife": (0, 0, 255),          # Bright red (safety alert)
    "scissors": (40, 40, 255),     # Red-orange (safety alert)
    "car": (255, 180, 100),        # Sky blue
    "bicycle": (255, 200, 120),
    "motorcycle": (240, 120, 100),
    "bus": (255, 120, 80),
    "truck": (220, 100, 60),
}


def get_class_color_bgr(label: str, class_id: int) -> tuple[int, int, int]:
    """Return a consistent, distinct BGR color for any COCO object class."""
    if label in CLASS_COLORS_BGR:
        return CLASS_COLORS_BGR[label]
    # Deterministic vivid color fallback for all other COCO classes
    hue = (class_id * 37) % 180
    hsv = np.uint8([[[hue, 210, 235]]])
    bgr = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0][0]
    return (int(bgr[0]), int(bgr[1]), int(bgr[2]))


class AnalyticsEngine:
    """
    Stateful per-session analytics engine.
    """

    @staticmethod
    def _ccw(A, B, C):
        return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])

    @staticmethod
    def _segments_intersect(A, B, C, D) -> bool:
        return AnalyticsEngine._ccw(A, C, D) != AnalyticsEngine._ccw(B, C, D) and \
               AnalyticsEngine._ccw(A, B, C) != AnalyticsEngine._ccw(A, B, D)

    @staticmethod
    def _cross_sign(A, B, C, D) -> int:
        ldx = D[0] - C[0]
        ldy = D[1] - C[1]
        mdx = B[0] - A[0]
        mdy = B[1] - A[1]
        cross = ldx * mdy - ldy * mdx
        if cross > 0: return 1   # "in"
        elif cross < 0: return -1  # "out"
        return 0

    def __init__(
        self,
        model_name: str = "yolo11n",
        zones: list = None,
        full_frame_classes: list = None,
        mode: str = "live",
        camera_id: str = "default",
        conf_threshold: float | None = None,
        monitoring_mode: str = "combined",
        calibration: dict | None = None,
    ):
        self.detector: OnnxDetector = get_detector(model_name, conf_threshold=conf_threshold)
        self.mode = mode
        self.camera_id = camera_id
        self.monitoring_mode = monitoring_mode if monitoring_mode in MONITORING_MODES else "combined"
        self.calibrator = DistanceCalibrator(calibration)
        
        # Tuned ByteTrack for low-FPS CPU edge streams (~5-10 FPS):
        # lost_track_buffer=90 (~9-18s occlusion tolerance), lower matching threshold for smoother recovery
        self.tracker = sv.ByteTrack(
            track_activation_threshold=self.detector.conf_threshold,
            lost_track_buffer=90,
            minimum_matching_threshold=0.75,
            frame_rate=10,
            minimum_consecutive_frames=1,
        )
        
        self.track_history: dict[int, list] = {}
        self.crossed_objects: dict[int, bool] = {}
        self.zone_crossed_objects: dict[str, set[int]] = {}
        self.parsed_zones: list[ParsedZone] = []
        self.full_frame_class_ids: list[int] = []
        
        # Stationary & short-term occlusion ID reassociation registry (camera-local, non-biometric)
        self._stable_id_map: dict[int, int] = {}         # raw_tracker_id -> stable_id
        self._stationary_registry: dict[int, dict] = {}  # stable_id -> {class_id, cx, cy, last_seen}
        self._safety_confirm_counts: dict[int, int] = {} # stable_id -> consecutive frames seen
        self._safety_alert_cooldown: dict[int, float] = {}
        
        # New timestamp tracking
        self.last_seen: dict[int, float] = {}
        self.zone_entry_times: dict[int, dict[str, float]] = {}  # track_id -> {zone_id: timestamp}
        self.zone_confirmed: dict[int, set[str]] = {}  # track_id -> {zone_id} once min_dwell met
        self.line_last_cross: dict[tuple[int, str], float] = {}  # (track_id, line_id) -> timestamp
        self.restricted_alert_cooldown: dict[tuple[int, str], float] = {}
        self.queue_high_since: dict[str, Optional[float]] = {}
        self.queue_last_sample: dict[str, float] = {}
        self.queue_alert_cooldown: dict[str, float] = {}
        self.object_classes: dict[int, int] = {} # track_id -> class_id

        if zones:
            self.set_zones(zones)
        if full_frame_classes:
            self.full_frame_class_ids = self._get_class_ids(full_frame_classes)
            
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=16, detectShadows=False)
        self.motion_threshold_pixels = 250
        self.last_result: Optional[AnalyticsResult] = None

    def set_zones(self, zones: list):
        self.parsed_zones = []
        self.zone_crossed_objects = {}
        for zone in zones:
            points = zone.get("points", [])
            if len(points) < 2: continue
            
            pts_rel = np.array([[p['x'], p['y']] for p in points], dtype=np.float32)
            z_type = zone.get("type", "polygon")
            if z_type == "polygon" and len(pts_rel) < 3: continue

            z_role = zone.get("role") or zone.get("zone_role") or "general"
            default_dwell = 1.0 if z_role == "restricted" else 0.0
            min_dwell = float(zone.get("min_dwell_seconds", default_dwell))
            z_id = zone.get("id", "")
            z_name = (zone.get("name") or zone.get("label") or z_id).strip() or z_id
                
            self.parsed_zones.append(ParsedZone(
                poly_rel=pts_rel,
                color=self._parse_color(zone.get("color", "#00ff00")),
                zone_id=z_id,
                classes=self._get_class_ids(zone.get("classes", [])),
                zone_type=z_type,
                direction=zone.get("direction", "both"),
                capacity=zone.get("capacity", 100),
                zone_role=z_role,
                min_dwell_seconds=min_dwell,
                queue_alert_threshold=int(zone.get("queue_alert_threshold", 5)),
                queue_alert_duration=float(zone.get("queue_alert_duration", 180.0)),
                zone_name=z_name,
            ))
            self.zone_crossed_objects[z_id] = set()

    def reset(self):
        self.track_history.clear()
        self.crossed_objects.clear()
        self.last_seen.clear()
        self.zone_entry_times.clear()
        self.zone_confirmed.clear()
        self.line_last_cross.clear()
        self.restricted_alert_cooldown.clear()
        self.queue_high_since.clear()
        self.queue_last_sample.clear()
        self.queue_alert_cooldown.clear()
        self.object_classes.clear()
        for v in self.zone_crossed_objects.values():
            v.clear()
        self.tracker = sv.ByteTrack(
            track_activation_threshold=self.detector.conf_threshold,
            minimum_matching_threshold=0.8,
            frame_rate=30,
        )
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=16, detectShadows=False)
        self.last_result = None

    def finalize_active_visits(self, current_time: Optional[float] = None) -> list[dict]:
        """Close all open zone visits (e.g. when a camera stops) and return exit events."""
        if current_time is None:
            current_time = time.time()
        exit_events = []
        for tid, zones_map in list(self.zone_entry_times.items()):
            for z_id, entry_ts in list(zones_map.items()):
                dwell = max(0.0, current_time - entry_ts)
                exit_events.append({
                    "timestamp": current_time,
                    "camera_id": self.camera_id,
                    "zone_id": z_id,
                    "event_type": "exit",
                    "track_id": tid,
                    "dwell_time": dwell,
                })
        self.zone_entry_times.clear()
        self.zone_confirmed.clear()
        return exit_events

    def _garbage_collect(self, current_time: float):
        """Purge state for objects not seen recently to prevent memory leaks in live mode."""
        if self.mode != "live":
            return
            
        timeout = 10.0 # seconds
        expired_tracks = [tid for tid, ts in self.last_seen.items() if current_time - ts > timeout]
        
        for tid in expired_tracks:
            self.track_history.pop(tid, None)
            self.crossed_objects.pop(tid, None)
            self.last_seen.pop(tid, None)
            self.zone_entry_times.pop(tid, None)
            self.zone_confirmed.pop(tid, None)
            self.object_classes.pop(tid, None)
            for z_id in self.zone_crossed_objects:
                self.zone_crossed_objects[z_id].discard(tid)

    @staticmethod
    def _compute_color_hist(frame: np.ndarray, box_xyxy) -> Optional[np.ndarray]:
        """Lightweight non-biometric HSV color histogram for occlusion reassociation."""
        if frame is None:
            return None
        h, w = frame.shape[:2]
        x1 = max(0, int(box_xyxy[0]))
        y1 = max(0, int(box_xyxy[1]))
        x2 = min(w, int(box_xyxy[2]))
        y2 = min(h, int(box_xyxy[3]))
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None
        crop = frame[y1:y2, x1:x2]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [12, 8], [0, 180, 0, 256])
        cv2.normalize(hist, hist, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
        return hist.flatten()

    def _resolve_stable_id(
        self,
        raw_id: int,
        cls_idx: int,
        cx_norm: float,
        cy_norm: float,
        now: float,
        hist: Optional[np.ndarray] = None,
        active_ids: Optional[set[int]] = None,
    ) -> int:
        """
        Keep stable camera-local IDs across short occlusions for BOTH people
        and objects using class + spatial proximity + non-biometric color histogram.
        Never merges two tracks that are simultaneously visible in the same frame.
        """
        active_ids = active_ids or set()
        if raw_id in self._stable_id_map and self._stable_id_map[raw_id] not in active_ids:
            stable_id = self._stable_id_map[raw_id]
        else:
            stable_id = raw_id
            is_stationary = cls_idx in STATIONARY_CLASS_IDS
            max_age = 300.0 if is_stationary else 30.0
            max_dist = 0.25 if is_stationary else 0.35

            best_id = None
            best_score = -1.0
            for sid, meta in self._stationary_registry.items():
                if sid in active_ids:
                    continue
                if meta["class_id"] != cls_idx:
                    continue
                age = now - meta["last_seen"]
                if age > max_age:
                    continue
                dist = float(np.hypot(cx_norm - meta["cx"], cy_norm - meta["cy"]))
                if dist > max_dist:
                    continue

                sim = 0.0
                if hist is not None and meta.get("hist") is not None:
                    sim = float(cv2.compareHist(hist, meta["hist"], cv2.HISTCMP_CORREL))

                # Accept strong spatial match for stationary objects or strong color+spatial match for people/movable
                if is_stationary:
                    if dist <= 0.16 or sim >= 0.45:
                        score = (1.0 - dist) + max(0.0, sim)
                        if score > best_score:
                            best_score = score
                            best_id = sid
                else:
                    if sim >= 0.50 or (dist <= 0.18 and age <= 12.0):
                        score = (1.0 - dist) + max(0.0, sim)
                        if score > best_score:
                            best_score = score
                            best_id = sid

            if best_id is not None:
                stable_id = best_id
            self._stable_id_map[raw_id] = stable_id

        self._stationary_registry[stable_id] = {
            "class_id": cls_idx,
            "cx": cx_norm,
            "cy": cy_norm,
            "last_seen": now,
            "hist": hist,
        }
        return stable_id

    def process_frame(self, frame: np.ndarray, scale: float = 1.0, current_time: Optional[float] = None) -> AnalyticsResult:
        if current_time is None:
            current_time = time.time()
            
        self._garbage_collect(current_time)

        h, w = frame.shape[:2]
        for z in self.parsed_zones:
            z.poly = (z.poly_rel * [w, h]).astype(np.int32)

        # Skip inference ONLY when no objects are currently tracked AND scene has no motion
        if self.mode == "live" and len(self.last_seen) == 0 and self.last_result is not None:
            small_frame = cv2.resize(frame, (320, max(1, int(320 * (h / w)))))
            fg_mask = self.bg_subtractor.apply(small_frame)
            motion_pixels = cv2.countNonZero(fg_mask)
            if motion_pixels < self.motion_threshold_pixels:
                return AnalyticsResult(
                    boxes=self.last_result.boxes,
                    total_count=self.last_result.total_count,
                    zone_counts=self.last_result.zone_counts,
                    resolution={"w": w, "h": h},
                )

        classes_arg = self._compute_required_classes()
        detections = self.detector.get_detections(frame, classes=classes_arg)
        tracked = self.tracker.update_with_detections(detections)

        boxes_data = []
        zone_events = []
        line_events = []
        track_events = []
        alerts = []
        
        # Track current frame's capacity per zone to emit alerts
        current_zone_occupancy = {z.zone_id: 0 for z in self.parsed_zones if z.zone_type == "polygon"}
        queue_events = []
        queue_zone_ids = {z.zone_id for z in self.parsed_zones if z.zone_role == "queue"}

        active_frame_ids: set[int] = set()
        if len(tracked) > 0 and tracked.tracker_id is not None:
            boxes_xyxy = tracked.xyxy
            track_ids = tracked.tracker_id
            class_ids = tracked.class_id
            scores = tracked.confidence

            for box_xyxy, track_id, cls_idx, conf in zip(
                boxes_xyxy, track_ids, class_ids, scores
            ):
                cls_idx = int(cls_idx)
                raw_track_id = int(track_id)
                cx_norm = float(((box_xyxy[0] + box_xyxy[2]) / 2.0) / max(1, w))
                cy_norm = float(((box_xyxy[1] + box_xyxy[3]) / 2.0) / max(1, h))
                hist = self._compute_color_hist(frame, box_xyxy)
                track_id = self._resolve_stable_id(
                    raw_track_id, cls_idx, cx_norm, cy_norm, current_time, hist=hist, active_ids=active_frame_ids
                )
                active_frame_ids.add(track_id)
                self.last_seen[track_id] = current_time
                self.object_classes[track_id] = cls_idx

                if self.full_frame_class_ids and cls_idx not in self.full_frame_class_ids:
                    continue

                # Safety-monitoring multi-frame confirmation (knife / scissors)
                if cls_idx in SAFETY_CLASS_IDS:
                    c_count = self._safety_confirm_counts.get(track_id, 0) + 1
                    self._safety_confirm_counts[track_id] = c_count
                    if c_count >= 2 and (current_time - self._safety_alert_cooldown.get(track_id, 0.0) >= 30.0):
                        self._safety_alert_cooldown[track_id] = current_time
                        obj_label = self.detector.names.get(cls_idx, f"class_{cls_idx}")
                        alerts.append({
                            "type": "safety_alert",
                            "message": f"Potential object of concern detected: {obj_label} #{track_id} (conf {float(conf):.2f}) — human review required",
                            "zone_id": "safety",
                            "track_id": track_id,
                            "object_class": obj_label,
                            "confidence": round(float(conf), 2),
                            "timestamp": current_time,
                        })
                
                inv_scale = 1.0 / scale
                bw = float(box_xyxy[2] - box_xyxy[0]) * inv_scale
                bh = float(box_xyxy[3] - box_xyxy[1]) * inv_scale
                cx = float((box_xyxy[0] + box_xyxy[2]) / 2) * inv_scale
                cy = float((box_xyxy[1] + box_xyxy[3]) / 2) * inv_scale
                # Use bottom-center (feet position) for accurate store line crossing & zone inclusion
                foot_x = int(cx)
                foot_y = int(float(box_xyxy[3]) * inv_scale)
                anchor = (foot_x, foot_y)

                track = self.track_history.setdefault(track_id, [])
                track.append(anchor)
                if len(track) > 30:
                    track.pop(0)
                    
                # Track event for heatmap grid
                track_events.append({
                    "timestamp": current_time,
                    "camera_id": self.camera_id,
                    "track_id": track_id,
                    "class_id": cls_idx,
                    "x": float(foot_x),
                    "y": float(foot_y)
                })

                in_zone = False
                in_zones = [] # Keep track of which zones we are currently inside
                max_dwell = 0.0

                if self.parsed_zones:
                    for zone in self.parsed_zones:
                        if zone.zone_role == "ignored":
                            continue
                        if zone.classes and cls_idx not in zone.classes:
                            continue
                        
                        if zone.zone_type == "polygon":
                            # Prefer bottom-center (feet); fall back to body center if bottom is clipped by webcam frame
                            dist = cv2.pointPolygonTest(zone.poly, anchor, False)
                            if dist < 0 and foot_y >= h - 8:
                                dist = cv2.pointPolygonTest(zone.poly, (int(cx), int(cy)), False)
                            if dist >= 0:
                                in_zone = True
                                in_zones.append(zone.zone_id)
                                current_zone_occupancy[zone.zone_id] += 1
                                
                                # Zone Entry Logic with minimum dwell confirmation
                                if track_id not in self.zone_entry_times:
                                    self.zone_entry_times[track_id] = {}
                                    
                                if zone.zone_id not in self.zone_entry_times[track_id]:
                                    self.zone_entry_times[track_id][zone.zone_id] = current_time
                                
                                dwell = current_time - self.zone_entry_times[track_id][zone.zone_id]
                                max_dwell = max(max_dwell, dwell)

                                confirmed_set = self.zone_confirmed.setdefault(track_id, set())
                                if zone.zone_id not in confirmed_set and dwell >= zone.min_dwell_seconds:
                                    confirmed_set.add(zone.zone_id)
                                    zone_events.append({
                                        "timestamp": current_time,
                                        "camera_id": self.camera_id,
                                        "zone_id": zone.zone_id,
                                        "zone_name": zone.zone_name,
                                        "event_type": "enter",
                                        "track_id": track_id,
                                        "dwell_time": round(dwell, 2)
                                    })
                                    if track_id not in self.crossed_objects:
                                        self.crossed_objects[track_id] = True
                                    self.zone_crossed_objects[zone.zone_id].add(track_id)

                                    if zone.zone_id in queue_zone_ids:
                                        queue_events.append({
                                            "event_type": "queue_join",
                                            "zone_id": zone.zone_id,
                                            "zone_name": zone.zone_name,
                                            "track_id": track_id,
                                            "queue_length": current_zone_occupancy[zone.zone_id],
                                            "timestamp": current_time,
                                        })

                                    # Restricted-area alert with 30s per-track cooldown
                                    if zone.zone_role == "restricted":
                                        cd_key = (track_id, zone.zone_id)
                                        if current_time - self.restricted_alert_cooldown.get(cd_key, 0.0) >= 30.0:
                                            self.restricted_alert_cooldown[cd_key] = current_time
                                            alerts.append({
                                                "type": "restricted_area",
                                                "message": f"Movement detected in restricted zone {zone.zone_name}",
                                                "zone_id": zone.zone_id,
                                                "zone_name": zone.zone_name,
                                                "track_id": track_id,
                                                "timestamp": current_time,
                                            })
                                
                        elif zone.zone_type == "line":
                            if len(zone.poly) >= 2 and len(track) >= 2:
                                p1 = track[-2]
                                p2 = track[-1]
                                line_start = tuple(zone.poly[0])
                                line_end = tuple(zone.poly[-1])
                                if AnalyticsEngine._segments_intersect(p1, p2, line_start, line_end):
                                    # Cooldown (1.5s) prevents oscillation when someone stands on the line
                                    cd_key = (track_id, zone.zone_id)
                                    if current_time - self.line_last_cross.get(cd_key, 0.0) < 1.5:
                                        continue
                                    self.line_last_cross[cd_key] = current_time
                                    sign = AnalyticsEngine._cross_sign(p1, p2, line_start, line_end)
                                    crossed_dir = "in" if sign > 0 else "out" if sign < 0 else "unknown"
                                    
                                    # Directional anomaly check
                                    if zone.direction != "both" and crossed_dir != "unknown" and crossed_dir != zone.direction:
                                        alerts.append({
                                            "type": "wrong_way",
                                            "message": f"Wrong way traversal detected on line {zone.zone_id}",
                                            "zone_id": zone.zone_id,
                                            "timestamp": current_time
                                        })
                                        
                                    line_events.append({
                                        "timestamp": current_time,
                                        "camera_id": self.camera_id,
                                        "line_id": zone.zone_id,
                                        "line_name": zone.zone_name,
                                        "direction": crossed_dir,
                                        "track_id": track_id
                                    })
                                    
                                    in_zone = True
                                    if track_id not in self.crossed_objects:
                                        self.crossed_objects[track_id] = True
                                    self.zone_crossed_objects[zone.zone_id].add(track_id)
                                    
                # Zone Exit Logic
                if track_id in self.zone_entry_times:
                    exited_zones = [z for z in self.zone_entry_times[track_id] if z not in in_zones]
                    for z_id in exited_zones:
                        entry_time = self.zone_entry_times[track_id].pop(z_id)
                        dwell = current_time - entry_time
                        zone_events.append({
                            "timestamp": current_time,
                            "camera_id": self.camera_id,
                            "zone_id": z_id,
                            "zone_name": next((pz.zone_name for pz in self.parsed_zones if pz.zone_id == z_id), z_id),
                            "event_type": "exit",
                            "track_id": track_id,
                            "dwell_time": dwell
                        })
                        if z_id in queue_zone_ids:
                            queue_events.append({
                                "event_type": "queue_leave",
                                "zone_id": z_id,
                                "track_id": track_id,
                                "wait_seconds": round(dwell, 1),
                                "timestamp": current_time,
                            })

                if not self.parsed_zones:
                    if track_id not in self.crossed_objects:
                        self.crossed_objects[track_id] = True

                boxes_data.append({
                    "id": track_id,
                    "x": float((cx - bw / 2) * scale),
                    "y": float((cy - bh / 2) * scale),
                    "w": float(bw * scale),
                    "h": float(bh * scale),
                    "class": cls_idx,
                    "conf": round(float(conf), 2),
                    "label": self.detector.names.get(cls_idx, f"class_{cls_idx}"),
                    "in_zone": in_zone,
                    "in_zones": in_zones,
                    "is_counted": track_id in self.crossed_objects,
                    "dwell_time": max_dwell
                })
                
        # Handle objects that completely disappeared (missed by YOLO for a bit)
        if len(tracked) == 0 or tracked.tracker_id is None:
            # We don't GC them immediately unless they timeout, but we could mark exit if they are missing
            pass
            
        # Capacity Alerts & Queue Monitoring
        queue_samples = []
        for zone in self.parsed_zones:
            if zone.zone_type == "polygon":
                occ = current_zone_occupancy[zone.zone_id]
                cap = zone.capacity
                if occ > cap * 0.8:
                    alerts.append({
                        "type": "capacity_warning",
                        "message": f"Zone {zone.zone_id} is at {occ}/{cap} capacity",
                        "zone_id": zone.zone_id,
                        "timestamp": current_time
                    })

                if zone.zone_role == "queue":
                    # Sample queue length every 5 seconds
                    last_s = self.queue_last_sample.get(zone.zone_id, 0.0)
                    if current_time - last_s >= 5.0:
                        self.queue_last_sample[zone.zone_id] = current_time
                        waits = [
                            current_time - zones_map[zone.zone_id]
                            for zones_map in self.zone_entry_times.values()
                            if zone.zone_id in zones_map
                        ]
                        avg_wait = sum(waits) / len(waits) if waits else 0.0
                        queue_samples.append({
                            "timestamp": current_time,
                            "camera_id": self.camera_id,
                            "zone_id": zone.zone_id,
                            "queue_length": occ,
                            "avg_wait_seconds": round(avg_wait, 2),
                        })

                    if occ >= zone.queue_alert_threshold:
                        if self.queue_high_since.get(zone.zone_id) is None:
                            self.queue_high_since[zone.zone_id] = current_time
                        elif current_time - self.queue_high_since[zone.zone_id] >= zone.queue_alert_duration:
                            if current_time - self.queue_alert_cooldown.get(zone.zone_id, 0.0) >= 120.0:
                                self.queue_alert_cooldown[zone.zone_id] = current_time
                                alerts.append({
                                    "type": "queue_threshold",
                                    "message": f"Queue in {zone.zone_id} has {occ} people — consider opening another counter",
                                    "zone_id": zone.zone_id,
                                    "timestamp": current_time,
                                })
                    else:
                        self.queue_high_since[zone.zone_id] = None

        # Calculate space / distance between pairs of detected objects (homography meters if calibrated)
        object_distances = []
        if len(boxes_data) >= 2:
            for i in range(len(boxes_data)):
                a = boxes_data[i]
                ax1, ay1 = a["x"], a["y"]
                ax2, ay2 = ax1 + a["w"], ay1 + a["h"]
                acx, acy = (ax1 + ax2) / 2.0, (ay1 + ay2) / 2.0
                a_foot_norm = (acx / max(1, w), ay2 / max(1, h))
                for j in range(i + 1, len(boxes_data)):
                    b = boxes_data[j]
                    bx1, by1 = b["x"], b["y"]
                    bx2, by2 = bx1 + b["w"], by1 + b["h"]
                    bcx, bcy = (bx1 + bx2) / 2.0, (by1 + by2) / 2.0
                    b_foot_norm = (bcx / max(1, w), by2 / max(1, h))
                    # Edge-to-edge gap (0 if overlapping)
                    dx_gap = max(0.0, max(ax1, bx1) - min(ax2, bx2))
                    dy_gap = max(0.0, max(ay1, by1) - min(ay2, by2))
                    gap_px = float(np.hypot(dx_gap, dy_gap))
                    center_px = float(np.hypot(acx - bcx, acy - bcy))
                    ground_m = (
                        self.calibrator.distance_between(a_foot_norm, b_foot_norm)
                        if self.calibrator.is_calibrated
                        else None
                    )
                    object_distances.append({
                        "id_a": a["id"],
                        "id_b": b["id"],
                        "label_a": a["label"],
                        "label_b": b["label"],
                        "gap_px": round(gap_px, 1),
                        "center_px": round(center_px, 1),
                        "ground_meters": ground_m,
                        "calibrated": self.calibrator.is_calibrated,
                        "p1": [int(acx), int(ay2)],
                        "p2": [int(bcx), int(by2)],
                    })

        final_result = AnalyticsResult(
            boxes=boxes_data,
            total_count=len(self.crossed_objects),
            zone_counts={z_id: len(objs) for z_id, objs in self.zone_crossed_objects.items()},
            resolution={"w": w, "h": h},
            zone_events=zone_events,
            line_events=line_events,
            track_events=track_events,
            alerts=alerts,
            queue_samples=queue_samples,
            zone_occupancy=current_zone_occupancy,
            object_distances=object_distances,
            queue_events=queue_events,
        )
        
        self.last_result = final_result
        return final_result

    def draw_annotations(self, frame: np.ndarray, result: AnalyticsResult, show_overlays: bool = True):
        if not show_overlays:
            return
        has_polygons = any(z.zone_type == "polygon" for z in self.parsed_zones)
        if has_polygons:
            overlay = frame.copy()
            for zone in self.parsed_zones:
                if zone.zone_type == "polygon":
                    cv2.fillPoly(overlay, [zone.poly], zone.color)
            cv2.addWeighted(overlay, 0.12, frame, 0.88, 0, frame)

        for zone in self.parsed_zones:
            pts = zone.poly
            num_pts = len(pts)
            segments = num_pts if zone.zone_type == "polygon" else num_pts - 1
            for i in range(segments):
                pt1 = tuple(pts[i])
                pt2 = tuple(pts[(i + 1) % num_pts])
                cv2.line(frame, pt1, pt2, zone.color, 2, cv2.LINE_AA)
            if num_pts > 0:
                zp = tuple(pts[0])
                cv2.putText(frame, zone.zone_name or zone.zone_id, (zp[0] + 4, max(18, zp[1] - 6)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, zone.color, 2, cv2.LINE_AA)

        for box in result.boxes:
            x1, y1 = int(box["x"]), int(box["y"])
            x2, y2 = int(box["x"] + box["w"]), int(box["y"] + box["h"])
            track_id = box["id"]
            cls_label = box["label"]
            color = get_class_color_bgr(cls_label, box["class"])

            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

            dwell = box.get("dwell_time", 0.0)
            dwell_str = f" {dwell:.1f}s" if dwell > 0 else ""
            label = f"{cls_label} #{track_id} {int(box['conf'] * 100)}%{dwell_str}"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(frame, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, y1), color, -1)
            cv2.putText(frame, label, (x1 + 4, max(th + 2, y1 - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20) if sum(color) > 420 else (255, 255, 255), 1, cv2.LINE_AA)

        # Draw space/distance between detected objects (nearest pairs up to 5)
        for pair in sorted(result.object_distances, key=lambda d: d["gap_px"])[:5]:
            p1 = tuple(pair["p1"])
            p2 = tuple(pair["p2"])
            line_color = (0, 220, 255) if pair["gap_px"] >= 40 else (0, 80, 255)
            cv2.line(frame, p1, p2, line_color, 2, cv2.LINE_AA)
            cv2.circle(frame, p1, 3, line_color, -1)
            cv2.circle(frame, p2, 3, line_color, -1)
            mid = ((p1[0] + p2[0]) // 2, (p1[1] + p2[1]) // 2)
            dist_txt = (
                f"{pair['ground_meters']:.2f}m"
                if pair.get("calibrated") and pair.get("ground_meters") is not None
                else f"{pair['gap_px']:.0f}px"
            )
            cv2.putText(frame, dist_txt, mid, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(frame, dist_txt, mid, cv2.FONT_HERSHEY_SIMPLEX, 0.5, line_color, 1, cv2.LINE_AA)

        y_offset = 40
        if not self.parsed_zones:
            count_text = f"Count: {result.total_count}"
            cv2.putText(frame, count_text, (20, y_offset),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(frame, count_text, (20, y_offset),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2, cv2.LINE_AA)
        else:
            for zone in self.parsed_zones:
                zone_count = result.zone_counts.get(zone.zone_id, 0)
                label_text = f"Zone {zone.zone_id[:8]}: {zone_count}" if len(zone.zone_id) > 8 else f"{zone.zone_id}: {zone_count}"
                
                cv2.putText(frame, label_text, (20, y_offset),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 4, cv2.LINE_AA)
                cv2.putText(frame, label_text, (20, y_offset),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, zone.color, 2, cv2.LINE_AA)
                
                y_offset += 40

    def _get_class_ids(self, class_names: list[str]) -> list[int]:
        if not class_names: return []
        name_to_id = {v: k for k, v in self.detector.names.items()}
        return [name_to_id[n] for n in class_names if n in name_to_id]

    def _compute_required_classes(self) -> list[int] | None:
        if self.full_frame_class_ids:
            return self.full_frame_class_ids
        if self.parsed_zones:
            required = set()
            for zone in self.parsed_zones:
                if not zone.classes:
                    return MONITORING_MODES.get(self.monitoring_mode)
                required.update(zone.classes)
            return list(required) if required else MONITORING_MODES.get(self.monitoring_mode)
        return MONITORING_MODES.get(self.monitoring_mode)

    @staticmethod
    def _parse_color(hex_color: str) -> tuple:
        hex_color = hex_color.lstrip("#")
        if len(hex_color) == 6:
            r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
            return (b, g, r)
        return (0, 255, 0)
