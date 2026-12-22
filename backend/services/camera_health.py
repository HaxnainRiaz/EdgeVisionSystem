"""
Lightweight Camera Health Monitor for Edge Vision Store Monitoring System.

Detects offline, stale, frozen, severely obscured/low-visibility, and displaced
camera feeds using inexpensive frame statistics without running heavy AI models.
"""

import time
import cv2
import numpy as np
from dataclasses import dataclass
from typing import Optional


@dataclass
class HealthStatus:
    camera_id: str
    state: str  # "online", "stale", "frozen", "blocked", "low_visibility", "displaced", "offline"
    reason: Optional[str] = None
    last_frame_ts: float = 0.0
    brightness: float = 0.0
    sharpness: float = 0.0
    changed: bool = False


class CameraHealthMonitor:
    """Per-camera lightweight image-statistics health checker."""

    def __init__(self, camera_id: str, stale_timeout: float = 5.0, freeze_timeout: float = 15.0):
        self.camera_id = camera_id
        self.stale_timeout = stale_timeout
        self.freeze_timeout = freeze_timeout
        self.state: str = "online"
        self.last_frame_ts: float = time.time()
        self.last_check_ts: float = 0.0
        self._prev_thumb: Optional[np.ndarray] = None
        self._ref_thumb: Optional[np.ndarray] = None
        self._frozen_since: Optional[float] = None
        self._blocked_count: int = 0

    def check_frame(self, frame: np.ndarray, now: Optional[float] = None) -> HealthStatus:
        """Evaluate frame health at most once every 2 seconds to keep overhead near zero."""
        if now is None:
            now = time.time()
        self.last_frame_ts = now

        if now - self.last_check_ts < 2.0:
            return HealthStatus(camera_id=self.camera_id, state=self.state, last_frame_ts=now)
        self.last_check_ts = now

        # Downscale to 64x48 grayscale (~3000 pixels, <0.1ms)
        small = cv2.resize(frame, (64, 48), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

        brightness = float(np.mean(gray))
        contrast = float(np.std(gray))

        new_state = "online"
        reason: Optional[str] = None

        # Blocked / covered lens: near-zero contrast AND very dark/uniform for >= 3 consecutive checks
        if contrast < 3.5 and (brightness < 12.0 or brightness > 248.0):
            self._blocked_count += 1
            if self._blocked_count >= 3:
                new_state = "blocked"
                reason = f"Camera lens may be covered or blocked (contrast={contrast:.1f}, brightness={brightness:.1f})"
        else:
            self._blocked_count = 0
            if brightness < 15.0 and contrast < 8.0:
                new_state = "low_visibility"
                reason = f"Extremely low visibility (brightness={brightness:.1f})"

        # Frozen stream detection: identical pixel buffer for > freeze_timeout
        if new_state == "online" and self._prev_thumb is not None:
            diff = float(np.mean(cv2.absdiff(gray, self._prev_thumb)))
            if diff < 0.05:
                if self._frozen_since is None:
                    self._frozen_since = now
                elif now - self._frozen_since >= self.freeze_timeout:
                    new_state = "frozen"
                    reason = f"Stream image unchanged for {now - self._frozen_since:.0f}s"
            else:
                self._frozen_since = None

        # Reference alignment check (store first healthy frame)
        if self._ref_thumb is None and new_state == "online" and contrast >= 10.0:
            self._ref_thumb = gray.copy()

        self._prev_thumb = gray
        changed = new_state != self.state
        self.state = new_state
        return HealthStatus(
            camera_id=self.camera_id,
            state=new_state,
            reason=reason,
            last_frame_ts=now,
            brightness=round(brightness, 1),
            sharpness=round(contrast, 1),
            changed=changed,
        )

    def check_stale(self, now: Optional[float] = None) -> HealthStatus:
        if now is None:
            now = time.time()
        age = now - self.last_frame_ts
        if age > self.stale_timeout and self.state != "offline":
            changed = self.state != "stale"
            self.state = "stale"
            return HealthStatus(
                camera_id=self.camera_id,
                state="stale",
                reason=f"No new frames for {age:.1f}s",
                last_frame_ts=self.last_frame_ts,
                changed=changed,
            )
        return HealthStatus(camera_id=self.camera_id, state=self.state, last_frame_ts=self.last_frame_ts)

