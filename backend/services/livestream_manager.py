"""
Livestream Manager: decoupled real-time video capture, preview encoding, AI inference,
and event broadcasting for Edge Vision Store Monitoring System.

Architecture:
  Capture Thread (or WebRTC frame push) -> 1-slot Latest-Frame Buffer
      ├── Preview Thread (shared JPEG encode only when viewers > 0, bounded queue=2)
      └── Inference Thread (rate-limited detection FPS, ByteTrack, zones/lines, DuckDB/SQLite)
"""

import collections
import json
import os
import queue
import threading
import time
from datetime import datetime, timezone
from typing import Optional

import cv2
import numpy as np

from services.analytics_engine import AnalyticsEngine, AnalyticsResult
from services.camera_health import CameraHealthMonitor
from services.duckdb_client import client as db_client
from services.metrics_collector import metrics_collector
from services.performance_manager import performance_manager
from services.video_capture import create_video_capture, get_capture_info

ALERTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "alerts",
)
os.makedirs(ALERTS_DIR, exist_ok=True)


def _utc_dt(ts: float) -> datetime:
    """Convert Unix epoch seconds to naive UTC datetime for consistent DuckDB storage."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)


class LivestreamManager:
    def __init__(self):
        self.active_streams: dict[str, "StreamContext"] = {}
        self.lock = threading.Lock()

    def get_or_create_stream(
        self,
        camera_id: str,
        zones=None,
        classes=None,
        model_name="yolo11n",
        fps=24,
        source=None,
        enable_hw_accel=True,
        conf_threshold=None,
    ):
        with self.lock:
            if camera_id not in self.active_streams:
                self.active_streams[camera_id] = StreamContext(
                    camera_id,
                    zones=zones,
                    classes=classes,
                    model_name=model_name,
                    fps=fps,
                    source=source,
                    enable_hw_accel=enable_hw_accel,
                    conf_threshold=conf_threshold,
                )
                self.active_streams[camera_id].start()
            return self.active_streams[camera_id]

    def update_stream_config(
        self,
        camera_id: str,
        zones=None,
        classes=None,
        fps: Optional[int] = None,
        conf_threshold: Optional[float] = None,
    ):
        with self.lock:
            ctx = self.active_streams.get(camera_id)
        if ctx:
            ctx.update_config(zones=zones, classes=classes, fps=fps, conf_threshold=conf_threshold)

    def stop_stream(self, camera_id: str):
        """Stop and remove a stream by camera ID."""
        with self.lock:
            stream = self.active_streams.pop(camera_id, None)
        if stream:
            stream.stop()

    def stop_all_streams(self):
        """Stop all active streams."""
        with self.lock:
            streams = list(self.active_streams.values())
            self.active_streams.clear()
        for stream in streams:
            stream.stop()


class StreamContext:
    def __init__(
        self,
        camera_id: str,
        zones=None,
        classes=None,
        model_name="yolo11n",
        fps=24,
        source=None,
        enable_hw_accel=True,
        conf_threshold=None,
    ):
        self.camera_id = camera_id
        self.source = source if source is not None else 0
        self.enable_hw_accel = enable_hw_accel
        self.target_fps = fps
        self.show_overlays = True

        # Thread-safe client queues (bounded to prevent memory bloat & lag)
        self.video_clients: list[queue.Queue] = []
        self.event_clients: list[queue.Queue] = []
        self._clients_lock = threading.Lock()

        self.analysis_state = "loading_model"
        self.engine = AnalyticsEngine(
            model_name=model_name,
            zones=zones,
            full_frame_classes=classes,
            mode="live",
            camera_id=camera_id,
            conf_threshold=conf_threshold,
        )
        self.health_monitor = CameraHealthMonitor(camera_id=camera_id)

        self._running = False
        self._capture_thread: Optional[threading.Thread] = None
        self._preview_thread: Optional[threading.Thread] = None
        self._inference_thread: Optional[threading.Thread] = None
        # Backward compatibility alias for tests inspecting _thread
        self._thread: Optional[threading.Thread] = None

        # 1-slot Latest-Frame Buffer
        self._frame_lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._latest_frame_ts: float = 0.0
        self._latest_frame_seq: int = 0
        self._latest_result: Optional[AnalyticsResult] = None
        self._latest_result_ts: float = 0.0
        self._latest_jpeg: Optional[bytes] = None

        self._frame_count = 0
        self.started_at = time.time()

        # Diagnostics counters
        self.diagnostics = {
            "frames_received": 0,
            "frames_analyzed": 0,
            "frames_skipped": 0,
            "total_detections": 0,
            "active_tracks": 0,
            "events_generated": 0,
            "events_persisted": 0,
            "last_inference_at": None,
            "last_event_at": None,
            "last_inference_ms": 0.0,
            "db_status": "ok",
            "health_state": "online",
        }

        # Server-side event ring buffer (NVR-style)
        self.recent_events = collections.deque(maxlen=200)
        self._event_write_buffer: list[dict] = []

        # Telemetry Buffers for DuckDB
        self.zone_events_buffer: list[tuple] = []
        self.line_events_buffer: list[tuple] = []
        self.track_events_buffer: list[tuple] = []
        self.queue_samples_buffer: list[tuple] = []
        self._alerts_buffer: list[tuple] = []
        self._last_db_flush = time.time()

        # SSE Event Throttling
        self._known_tracks: set[int] = set()
        self._track_last_event: dict = {}
        self._track_zones: dict[int, str] = {}
        self._pair_last_event: dict[tuple[int, int], float] = {}
        self._sse_cooldown = 5.0
        self._preload_recent_events()

    # ── Client Subscription Helpers ─────────────────────────

    def add_video_client(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=2)
        with self._clients_lock:
            self.video_clients.append(q)
        return q

    def remove_video_client(self, q: queue.Queue):
        with self._clients_lock:
            if q in self.video_clients:
                self.video_clients.remove(q)

    def add_event_client(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=100)
        with self._clients_lock:
            self.event_clients.append(q)
        return q

    def remove_event_client(self, q: queue.Queue):
        with self._clients_lock:
            if q in self.event_clients:
                self.event_clients.remove(q)

    def _broadcast_jpeg(self, frame_bytes: bytes):
        with self._clients_lock:
            clients = list(self.video_clients)
        for q in clients:
            try:
                if q.full():
                    try:
                        q.get_nowait()  # Drop oldest frame so viewer always sees latest
                    except queue.Empty:
                        pass
                q.put_nowait(frame_bytes)
            except Exception:
                pass

    def _broadcast_event(self, event_json: str):
        with self._clients_lock:
            clients = list(self.event_clients)
        for q in clients:
            try:
                q.put_nowait(event_json)
            except Exception:
                pass

    def update_config(
        self,
        zones=None,
        classes=None,
        fps: Optional[int] = None,
        conf_threshold: Optional[float] = None,
    ):
        if zones is not None:
            self.engine.set_zones(zones)
        if classes is not None:
            self.engine.full_frame_class_ids = self.engine._get_class_ids(classes)
        if fps is not None:
            self.target_fps = fps
        if conf_threshold is not None:
            self.engine.detector.conf_threshold = conf_threshold

    def push_external_frame(self, frame: np.ndarray):
        """Accept a frame pushed externally (e.g. from WebRTC mobile camera)."""
        now = time.time()
        preset = performance_manager.get_preset()
        h, w = frame.shape[:2]
        if w > preset.max_width:
            scale = preset.max_width / float(w)
            frame = cv2.resize(frame, (preset.max_width, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)

        with self._frame_lock:
            self._latest_frame = frame
            self._latest_frame_ts = now
            self._latest_frame_seq += 1
        self.diagnostics["frames_received"] += 1
        self.health_monitor.last_frame_ts = now

    # ── Lifecycle ────────────────────────────────────────────

    def start(self):
        if self._running:
            return
        self._running = True
        self.analysis_state = "waiting_for_frames"
        metrics_collector.register_camera(self.camera_id)

        if self.source != "webrtc":
            self._capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
            self._capture_thread.start()
            self._thread = self._capture_thread

        self._preview_thread = threading.Thread(target=self._preview_loop, daemon=True)
        self._preview_thread.start()

        self._inference_thread = threading.Thread(target=self._inference_loop, daemon=True)
        self._inference_thread.start()

    def stop(self):
        self._running = False
        self.analysis_state = "stopped"
        for t in (self._capture_thread, self._preview_thread, self._inference_thread):
            if t and t.is_alive():
                t.join(timeout=2)

        # Finalize any active zone visits before flushing
        now = time.time()
        for ze in self.engine.finalize_active_visits(now):
            self.zone_events_buffer.append(
                (_utc_dt(ze["timestamp"]), ze["camera_id"], ze["zone_id"], ze["event_type"], ze["track_id"], ze["dwell_time"])
            )

        metrics_collector.remove_camera(self.camera_id)
        self._flush_duckdb()

    # ── Persistence ──────────────────────────────────────────

    def _flush_duckdb(self):
        try:
            inserted = (
                len(self.zone_events_buffer)
                + len(self.line_events_buffer)
                + len(self.queue_samples_buffer)
            )
            db_client.insert_zone_events(self.zone_events_buffer)
            db_client.insert_line_events(self.line_events_buffer)
            db_client.insert_object_tracks(self.track_events_buffer)
            db_client.insert_queue_samples(self.queue_samples_buffer)
            self.diagnostics["events_persisted"] += inserted
            self.diagnostics["db_status"] = "ok"
        except Exception as e:
            self.diagnostics["db_status"] = f"error: {e}"
            print(f"[Livestream] DuckDB flush failed: {e}")
        finally:
            self.zone_events_buffer.clear()
            self.line_events_buffer.clear()
            self.track_events_buffer.clear()
            self.queue_samples_buffer.clear()
        self._flush_sqlite_events()
        self._flush_sqlite_alerts()

    def _flush_sqlite_events(self):
        if not self._event_write_buffer:
            return
        events = self._event_write_buffer[:]
        self._event_write_buffer.clear()
        try:
            import sqlite3
            from config import settings
            conn = sqlite3.connect(settings.database_path)
            conn.executemany(
                "INSERT INTO livestream_events (camera_id, type, message, zone, timestamp) VALUES (?,?,?,?,?)",
                [(self.camera_id, e["type"], e["message"], e.get("zone"), e["timestamp"]) for e in events],
            )
            conn.commit()
            conn.close()
        except Exception as ex:
            print(f"[Livestream] SQLite event flush failed: {ex}")

    def _flush_sqlite_alerts(self):
        if not self._alerts_buffer:
            return
        alerts = self._alerts_buffer[:]
        self._alerts_buffer.clear()
        try:
            import sqlite3
            from config import settings
            conn = sqlite3.connect(settings.database_path)
            conn.executemany(
                "INSERT INTO alerts (camera_id, zone_id, alert_type, severity, message, snapshot_path, timestamp) VALUES (?,?,?,?,?,?,?)",
                alerts,
            )
            conn.commit()
            conn.close()
        except Exception as ex:
            print(f"[Livestream] SQLite alert flush failed: {ex}")

    def _record_health_event(self, status: str, reason: Optional[str], ts: float):
        try:
            import sqlite3
            from config import settings
            conn = sqlite3.connect(settings.database_path)
            conn.execute(
                "INSERT INTO camera_health_events (camera_id, status, reason, timestamp) VALUES (?,?,?,?)",
                (self.camera_id, status, reason, ts),
            )
            conn.commit()
            conn.close()
        except Exception as ex:
            print(f"[Livestream] Health event log failed: {ex}")

    def _preload_recent_events(self):
        try:
            import sqlite3
            from config import settings
            conn = sqlite3.connect(settings.database_path)
            rows = conn.execute(
                "SELECT type, message, zone, timestamp FROM livestream_events "
                "WHERE camera_id = ? ORDER BY timestamp DESC LIMIT 200",
                (self.camera_id,),
            ).fetchall()
            conn.close()
            for row in reversed(rows):
                self.recent_events.append({
                    "type": row[0],
                    "message": row[1],
                    "zone": row[2],
                    "timestamp": row[3],
                })
        except Exception as ex:
            print(f"[Livestream] Event preload failed: {ex}")

    # ── Thread 1: Video Capture ──────────────────────────────

    def _capture_loop(self):
        cap = create_video_capture(self.source, enable_hw_accel=self.enable_hw_accel)

        if not cap.isOpened() or not cap.read()[0]:
            print(f"[Livestream] Cannot open source {self.source}. Falling back to dummy feed.")
            cap.release()
            self.analysis_state = "disconnected"
            self._record_health_event("offline", f"Cannot open source {self.source}", time.time())
            self._dummy_loop()
            return

        info = get_capture_info(cap)
        print(f"[Livestream] Camera {self.camera_id} info: {info}")

        frame_times: list[float] = []
        reconnect_attempts = 0

        while self._running:
            loop_start = time.time()
            ret, frame = cap.read()
            if not ret:
                reconnect_attempts += 1
                self.analysis_state = "disconnected"
                if reconnect_attempts == 1:
                    self._record_health_event("offline", "Stream disconnected; reconnecting", time.time())
                print(f"[Livestream] Lost connection to {self.camera_id}, reconnecting...")
                cap.release()
                time.sleep(min(5.0, 1.0 * reconnect_attempts))
                cap = create_video_capture(self.source, enable_hw_accel=self.enable_hw_accel)
                continue

            if reconnect_attempts > 0:
                self._record_health_event("online", "Stream reconnected", time.time())
                reconnect_attempts = 0

            now = time.time()
            frame_times.append(now)
            if len(frame_times) > 30:
                frame_times.pop(0)
            if len(frame_times) >= 2:
                input_fps = len(frame_times) / max(0.001, frame_times[-1] - frame_times[0])
                metrics_collector.update_camera_input_fps(self.camera_id, input_fps)

            # Resize once to preset max_width so downstream preview & inference stay lightweight
            preset = performance_manager.get_preset()
            h, w = frame.shape[:2]
            if w > preset.max_width:
                scale = preset.max_width / float(w)
                frame = cv2.resize(
                    frame,
                    (preset.max_width, max(1, int(h * scale))),
                    interpolation=cv2.INTER_AREA,
                )

            health = self.health_monitor.check_frame(frame, now)
            self.diagnostics["health_state"] = health.state
            if health.changed:
                self._record_health_event(health.state, health.reason, now)
                if health.state == "blocked":
                    ev = {
                        "type": "camera_blocked",
                        "message": "picture detail near zero",
                        "zone": "camera_health",
                        "timestamp": now,
                    }
                    self.recent_events.append(ev)
                    self._event_write_buffer.append(ev)
                    self._broadcast_event(json.dumps(ev))
                elif health.state == "offline":
                    ev = {
                        "type": "camera_offline",
                        "message": health.reason or "stream disconnected",
                        "zone": "camera_health",
                        "timestamp": now,
                    }
                    self.recent_events.append(ev)
                    self._event_write_buffer.append(ev)
                    self._broadcast_event(json.dumps(ev))
                if health.state in ("blocked", "frozen", "low_visibility"):
                    self._alerts_buffer.append(
                        (self.camera_id, None, f"camera_{health.state}", "warning", health.reason or health.state, None, now)
                    )

            with self._frame_lock:
                self._latest_frame = frame
                self._latest_frame_ts = now
                self._latest_frame_seq += 1

            self.diagnostics["frames_received"] += 1

            cap_fps = max(10, min(self.target_fps, 20))
            sleep_time = (1.0 / cap_fps) - (time.time() - loop_start)
            if sleep_time > 0:
                time.sleep(sleep_time)

        cap.release()

    # ── Thread 2: Shared Preview Encoder ─────────────────────

    def _preview_loop(self):
        last_encoded_seq = -1
        while self._running:
            loop_start = time.time()
            with self._clients_lock:
                has_viewers = len(self.video_clients) > 0

            if not has_viewers:
                time.sleep(0.2)
                continue

            with self._frame_lock:
                frame = self._latest_frame
                seq = self._latest_frame_seq
                result = self._latest_result
                result_ts = self._latest_result_ts

            if frame is None or seq == last_encoded_seq:
                time.sleep(0.03)
                continue

            last_encoded_seq = seq
            display = frame.copy()
            # Only draw overlays if detections are fresh (< 1.5s old)
            if result is not None and (time.time() - result_ts) < 1.5:
                self.engine.draw_annotations(display, result, show_overlays=self.show_overlays)

            preset = performance_manager.get_preset()
            ret, buffer = cv2.imencode(
                ".jpg", display, [int(cv2.IMWRITE_JPEG_QUALITY), preset.jpeg_quality]
            )
            if ret:
                frame_bytes = buffer.tobytes()
                self._latest_jpeg = frame_bytes
                self._broadcast_jpeg(frame_bytes)

            preview_fps = performance_manager.effective_preview_fps(self.target_fps)
            sleep_time = (1.0 / preview_fps) - (time.time() - loop_start)
            if sleep_time > 0:
                time.sleep(sleep_time)

    # ── Thread 3: Rate-Limited AI Inference ──────────────────

    def _inference_loop(self):
        last_seq = -1
        while self._running:
            loop_start = time.time()
            with self._frame_lock:
                frame = self._latest_frame
                seq = self._latest_frame_seq
                frame_ts = self._latest_frame_ts

            if frame is None:
                stale = self.health_monitor.check_stale()
                if stale.changed:
                    self._record_health_event(stale.state, stale.reason, time.time())
                time.sleep(0.1)
                continue

            if seq == last_seq:
                time.sleep(0.02)
                continue

            skipped_delta = max(0, (seq - last_seq - 1)) if last_seq >= 0 else 0
            self.diagnostics["frames_skipped"] += skipped_delta
            last_seq = seq

            frame_copy = frame.copy()
            t0 = time.perf_counter()
            result = self.engine.process_frame(frame_copy, current_time=frame_ts)
            infer_ms = (time.perf_counter() - t0) * 1000.0

            with self._frame_lock:
                self._latest_result = result
                self._latest_result_ts = frame_ts

            self._frame_count += 1
            self.diagnostics["frames_analyzed"] += 1
            self.diagnostics["total_detections"] += len(result.boxes)
            self.diagnostics["active_tracks"] = len(result.boxes)
            self.diagnostics["last_inference_at"] = frame_ts
            self.diagnostics["last_inference_ms"] = round(infer_ms, 1)

            if not self.engine.parsed_zones:
                self.analysis_state = "missing_zones" if len(result.boxes) == 0 else "ai_active"
            elif len(result.boxes) == 0:
                self.analysis_state = "no_people_detected"
            else:
                self.analysis_state = "ai_active"

            metrics_collector.record_camera_frame(
                self.camera_id,
                processed=True,
                had_detection=len(result.boxes) > 0,
            )

            # Buffer DuckDB events using UTC timestamps
            for ze in result.zone_events:
                self.zone_events_buffer.append(
                    (_utc_dt(ze["timestamp"]), ze["camera_id"], ze["zone_id"], ze["event_type"], ze["track_id"], ze["dwell_time"])
                )
            for le in result.line_events:
                self.line_events_buffer.append(
                    (_utc_dt(le["timestamp"]), le["camera_id"], le["line_id"], le["direction"], le["track_id"])
                )
            for te in result.track_events:
                self.track_events_buffer.append(
                    (_utc_dt(te["timestamp"]), te["camera_id"], te["track_id"], te["class_id"], te["x"], te["y"])
                )
            for qs in result.queue_samples:
                self.queue_samples_buffer.append(
                    (_utc_dt(qs["timestamp"]), qs["camera_id"], qs["zone_id"], qs["queue_length"], qs["avg_wait_seconds"])
                )

            # Save alerts + optional snapshot for restricted-area / queue / safety alerts
            for alert in result.alerts:
                snap_path = None
                if alert.get("type") in ("restricted_area", "queue_threshold", "safety_alert"):
                    snap_name = f"{self.camera_id}_{int(frame_ts * 1000)}_{alert['type']}.jpg"
                    snap_full = os.path.join(ALERTS_DIR, snap_name)
                    cv2.imwrite(snap_full, frame_copy, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
                    snap_path = snap_name
                self._alerts_buffer.append((
                    self.camera_id,
                    alert.get("zone_id"),
                    alert.get("type", "alert"),
                    "critical" if alert.get("type") in ("restricted_area", "safety_alert") else "warning",
                    alert.get("message", "Alert"),
                    snap_path,
                    alert.get("timestamp", frame_ts),
                ))

            # Emit SSE events
            self._emit_sse_events(result, frame_ts)

            # Flush DuckDB/SQLite every 5 seconds
            now = time.time()
            if now - self._last_db_flush >= 5.0:
                self._flush_duckdb()
                self._last_db_flush = now

            detect_fps = performance_manager.effective_detect_fps(self.target_fps)
            sleep_time = (1.0 / detect_fps) - (time.time() - loop_start)
            if sleep_time > 0:
                time.sleep(sleep_time)

    def _emit_sse_events(self, result: AnalyticsResult, current_time: float):
        ws_events = []
        box_labels = {box["id"]: box["label"] for box in result.boxes}

        for box in result.boxes:
            track_id = box.get("id")
            label = box["label"]
            in_zones = box.get("in_zones") or []
            active_zone = in_zones[0] if in_zones else None
            dwell_time = box.get("dwell_time", 0.0)
            point = {"x": box["x"] + box["w"] / 2, "y": box["y"] + box["h"]}

            if track_id is not None:
                if track_id not in self._known_tracks:
                    self._known_tracks.add(track_id)
                    self._track_last_event[track_id] = current_time
                    if active_zone:
                        self._track_zones[track_id] = active_zone
                    ws_events.append({
                        "type": label.lower(),
                        "message": f"{label} #{track_id} detected" + (f" in {active_zone}" if active_zone else ""),
                        "zone": active_zone or "",
                        "timestamp": current_time,
                        "point": point,
                    })
                    continue

                prev_zone = self._track_zones.get(track_id)
                if active_zone and prev_zone != active_zone:
                    self._track_zones[track_id] = active_zone
                    self._track_last_event[track_id] = current_time
                    ws_events.append({
                        "type": "zone_visit_start",
                        "message": f"ZONE ENTER | {label} #{track_id} | {active_zone}",
                        "zone": active_zone,
                        "timestamp": current_time,
                        "point": point,
                    })
                    continue

                last_emit = self._track_last_event.get(track_id, 0)
                if active_zone and current_time - last_emit >= self._sse_cooldown and dwell_time > 0:
                    self._track_last_event[track_id] = current_time
                    ws_events.append({
                        "type": label.lower(),
                        "message": f"{label} #{track_id} in {active_zone} · {dwell_time:.0f}s",
                        "zone": active_zone,
                        "timestamp": current_time,
                        "point": point,
                    })

        for alert in result.alerts:
            if alert.get("type") == "restricted_area":
                tid = alert.get("track_id", "?")
                lbl = box_labels.get(tid, "person")
                ws_events.append({
                    "type": "restricted_entry",
                    "message": f"RESTRICTED AREA | {lbl} #{tid} | {alert.get('zone_id')} (snapshot saved)",
                    "zone": alert.get("zone_id"),
                    "timestamp": alert.get("timestamp", current_time),
                })
            else:
                ws_events.append(alert)

        for ze in result.zone_events:
            lbl = box_labels.get(ze["track_id"], "person")
            if ze["event_type"] == "enter":
                ws_events.append({
                    "type": "zone_visit_start",
                    "message": f"ZONE ENTER | {lbl} #{ze['track_id']} | {ze['zone_id']}",
                    "zone": ze["zone_id"],
                    "timestamp": ze["timestamp"],
                })
            elif ze["event_type"] == "exit" and ze["dwell_time"] >= 1.0:
                dwell = ze["dwell_time"]
                ws_events.append({
                    "type": "zone_visit_end",
                    "message": f"ZONE EXIT | {lbl} #{ze['track_id']} | {ze['zone_id']} | {dwell:.0f}s",
                    "zone": ze["zone_id"],
                    "timestamp": ze["timestamp"],
                })

        for qe in result.queue_events:
            lbl = box_labels.get(qe["track_id"], "person")
            if qe["event_type"] == "queue_join":
                ws_events.append({
                    "type": "queue_join",
                    "message": f"QUEUE JOIN | {lbl} #{qe['track_id']} | {qe['zone_id']} (len {qe['queue_length']})",
                    "zone": qe["zone_id"],
                    "timestamp": qe["timestamp"],
                })
            elif qe["event_type"] == "queue_leave":
                ws_events.append({
                    "type": "queue_leave",
                    "message": f"QUEUE LEAVE | {lbl} #{qe['track_id']} | {qe['zone_id']} | wait {qe['wait_seconds']:.0f}s",
                    "zone": qe["zone_id"],
                    "timestamp": qe["timestamp"],
                })

        for qs in result.queue_samples:
            ws_events.append({
                "type": "queue_length",
                "message": f"QUEUE | {qs['zone_id']} | {qs['queue_length']} people",
                "zone": qs["zone_id"],
                "timestamp": qs["timestamp"],
            })

        for le in result.line_events:
            direction = le["direction"]
            ev_type = "entry" if direction == "in" else "exit" if direction == "out" else "line_cross"
            lbl = box_labels.get(le["track_id"], "person")
            ws_events.append({
                "type": ev_type,
                "message": f"{ev_type.upper()} | {lbl} #{le['track_id']} | {le['line_id']}",
                "zone": le["line_id"],
                "timestamp": le["timestamp"],
                "direction": direction,
            })

        # Emit throttled object_distance events (every 5s per pair)
        for pair in result.object_distances[:3]:
            key = (min(pair["id_a"], pair["id_b"]), max(pair["id_a"], pair["id_b"]))
            if current_time - self._pair_last_event.get(key, 0.0) >= 5.0:
                self._pair_last_event[key] = current_time
                dist_label = (
                    f"{pair['ground_meters']:.2f}m"
                    if pair.get("calibrated") and pair.get("ground_meters") is not None
                    else f"{pair['gap_px']:.0f}px"
                )
                ws_events.append({
                    "type": "object_distance",
                    "message": f"DISTANCE | {pair['label_a']} #{pair['id_a']} ↔ {pair['label_b']} #{pair['id_b']} | {dist_label}",
                    "zone": "",
                    "timestamp": current_time,
                })

        if result.zone_counts or result.total_count > 0 or result.zone_occupancy:
            ws_events.append({
                "type": "zone_update",
                "zone_counts": result.zone_counts,
                "zone_occupancy": result.zone_occupancy,
                "total_count": result.total_count,
                "active_tracks": len(result.boxes),
                "timestamp": current_time,
            })

        if self._frame_count % 150 == 0:
            stale_cutoff = current_time - 30.0
            stale_ids = [k for k, v in self._track_last_event.items() if v < stale_cutoff]
            for k in stale_ids:
                self._track_last_event.pop(k, None)
                self._known_tracks.discard(k)
                self._track_zones.pop(k, None)

        for ev in ws_events:
            if ev.get("type") != "zone_update":
                self.recent_events.append(ev)
                self._event_write_buffer.append(ev)
                self.diagnostics["events_generated"] += 1
                self.diagnostics["last_event_at"] = current_time
            self._broadcast_event(json.dumps(ev))

    def _dummy_loop(self):
        target_fps = 5
        frame_interval = 1.0 / target_fps
        x, y = 100, 100
        dx, dy = 15, 15

        while self._running:
            start_time = time.time()
            frame = np.zeros((360, 640, 3), dtype=np.uint8)
            frame[:] = (40, 40, 40)

            x += dx
            y += dy
            if x <= 0 or x >= 640 - 50:
                dx *= -1
            if y <= 0 or y >= 360 - 50:
                dy *= -1

            cv2.rectangle(frame, (x, y), (x + 50, y + 50), (0, 0, 255), -1)
            cv2.putText(frame, "NO CAMERA FEED AVAILABLE", (100, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)

            with self._clients_lock:
                has_viewers = len(self.video_clients) > 0
            if has_viewers:
                ret, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 60])
                if ret:
                    self._broadcast_jpeg(buffer.tobytes())

            elapsed = time.time() - start_time
            if (frame_interval - elapsed) > 0:
                time.sleep(frame_interval - elapsed)


livestream_manager = LivestreamManager()
