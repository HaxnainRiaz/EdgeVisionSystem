"""
Perspective-aware ground-plane distance calibration using planar homography.

Users provide at least 4 normalized image points (x, y in [0, 1]) paired with
known real-world floor coordinates (world_x, world_y in meters). No arbitrary
pixel-to-meter constant is ever used: when uncalibrated, callers receive
{"calibrated": False, "status": "Calibration Required"}.
"""

from typing import Optional
import cv2
import numpy as np


class DistanceCalibrator:
    """Computes real-world ground-plane distances (meters) via homography."""

    def __init__(self, calibration: Optional[dict] = None):
        self.H: Optional[np.ndarray] = None
        self.camera_height_m: Optional[float] = None
        self.camera_ground_xy: tuple[float, float] = (0.0, 0.0)
        self.reference_points: list[dict] = []
        self.validation_error_m: Optional[float] = None
        if calibration:
            self.load(calibration)

    @property
    def is_calibrated(self) -> bool:
        return self.H is not None

    def load(self, calibration: dict) -> bool:
        """Fit a homography from normalized image points to metric floor coordinates."""
        pts = calibration.get("reference_points") or []
        if len(pts) < 4:
            self.H = None
            return False

        img_pts = np.array([[float(p["img_x"]), float(p["img_y"])] for p in pts], dtype=np.float32)
        world_pts = np.array([[float(p["world_x"]), float(p["world_y"])] for p in pts], dtype=np.float32)

        H, _ = cv2.findHomography(img_pts, world_pts, method=cv2.RANSAC, ransacReprojThreshold=0.1)
        if H is None:
            self.H = None
            return False

        self.H = H
        self.reference_points = pts
        ch = calibration.get("camera_height_m")
        self.camera_height_m = float(ch) if ch is not None else None
        cg = calibration.get("camera_ground_xy")
        if cg and len(cg) == 2:
            self.camera_ground_xy = (float(cg[0]), float(cg[1]))

        # Compute mean reprojection error across reference points in meters
        reproj = cv2.perspectiveTransform(img_pts.reshape(-1, 1, 2), H).reshape(-1, 2)
        errs = np.linalg.norm(reproj - world_pts, axis=1)
        self.validation_error_m = round(float(np.mean(errs)), 4)
        return True

    def to_world_meters(self, norm_x: float, norm_y: float) -> Optional[tuple[float, float]]:
        """Project a normalized image point (0..1, 0..1) onto the ground plane (meters)."""
        if self.H is None:
            return None
        pt = np.array([[[float(norm_x), float(norm_y)]]], dtype=np.float32)
        out = cv2.perspectiveTransform(pt, self.H)[0][0]
        if not np.all(np.isfinite(out)):
            return None
        return float(out[0]), float(out[1])

    def distance_between(
        self,
        norm_p1: tuple[float, float],
        norm_p2: tuple[float, float],
    ) -> Optional[float]:
        """Return ground-plane Euclidean distance in meters, or None if uncalibrated."""
        w1 = self.to_world_meters(*norm_p1)
        w2 = self.to_world_meters(*norm_p2)
        if w1 is None or w2 is None:
            return None
        return round(float(np.hypot(w1[0] - w2[0], w1[1] - w2[1])), 2)

    def distance_from_camera(self, norm_p: tuple[float, float]) -> Optional[float]:
        """Return ground-plane distance from camera's floor projection (meters)."""
        w = self.to_world_meters(*norm_p)
        if w is None:
            return None
        cx, cy = self.camera_ground_xy
        return round(float(np.hypot(w[0] - cx, w[1] - cy)), 2)

    def to_dict(self) -> dict:
        return {
            "calibrated": self.is_calibrated,
            "status": "Calibrated" if self.is_calibrated else "Calibration Required",
            "camera_height_m": self.camera_height_m,
            "camera_ground_xy": list(self.camera_ground_xy),
            "reference_points": self.reference_points,
            "validation_error_m": self.validation_error_m,
        }
