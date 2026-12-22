"""
Intelligent Performance Manager for Edge Vision Store Monitoring System.

Monitors CPU, RAM, inference latency, and active stream load, and provides
hardware-aware presets plus hysteresis-controlled overload protection.
"""

import time
import threading
import psutil
from dataclasses import dataclass, asdict
from typing import Dict, Optional


@dataclass
class PerformancePreset:
    name: str
    label: str
    max_width: int
    max_height: int
    preview_fps: int
    detect_fps: int
    model_input_size: int
    jpeg_quality: int
    model_name: str


PRESETS: Dict[str, PerformancePreset] = {
    "low_resource": PerformancePreset(
        name="low_resource",
        label="Low Resource (CPU Saver)",
        max_width=640,
        max_height=360,
        preview_fps=10,
        detect_fps=4,
        model_input_size=320,
        jpeg_quality=55,
        model_name="yolo11n",
    ),
    "balanced": PerformancePreset(
        name="balanced",
        label="Balanced (Recommended)",
        max_width=640,
        max_height=480,
        preview_fps=15,
        detect_fps=5,
        model_input_size=640,
        jpeg_quality=65,
        model_name="yolo11n",
    ),
    "high_accuracy": PerformancePreset(
        name="high_accuracy",
        label="Higher Accuracy",
        max_width=1280,
        max_height=720,
        preview_fps=20,
        detect_fps=8,
        model_input_size=640,
        jpeg_quality=75,
        model_name="yolo11n",
    ),
}


class PerformanceManager:
    """Monitors system load and enforces hysteresis-based throttling when overloaded."""

    def __init__(self):
        self._lock = threading.Lock()
        self.active_preset: str = "balanced"
        self.degraded: bool = False
        self.degraded_reason: Optional[str] = None
        self.last_state_change: float = 0.0
        self.hysteresis_seconds: float = 15.0
        self.cpu_high_threshold: float = 82.0
        self.cpu_recover_threshold: float = 65.0
        self.mem_high_threshold: float = 88.0
        self.mem_recover_threshold: float = 75.0
        self._throttle_factor: float = 1.0  # 1.0 = normal, 0.6 = throttled

    def get_preset(self, name: Optional[str] = None) -> PerformancePreset:
        key = name or self.active_preset
        return PRESETS.get(key, PRESETS["balanced"])

    def set_preset(self, name: str) -> PerformancePreset:
        if name not in PRESETS:
            raise ValueError(f"Unknown preset '{name}'. Available: {list(PRESETS.keys())}")
        with self._lock:
            self.active_preset = name
        return PRESETS[name]

    def evaluate(self, active_cameras: int = 0) -> dict:
        """Evaluate current system pressure with hysteresis."""
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent
        now = time.time()

        with self._lock:
            if not self.degraded:
                if (cpu >= self.cpu_high_threshold or mem >= self.mem_high_threshold) and (
                    now - self.last_state_change >= self.hysteresis_seconds
                ):
                    self.degraded = True
                    self.last_state_change = now
                    self._throttle_factor = 0.6
                    reasons = []
                    if cpu >= self.cpu_high_threshold:
                        reasons.append(f"CPU {cpu:.0f}%")
                    if mem >= self.mem_high_threshold:
                        reasons.append(f"RAM {mem:.0f}%")
                    self.degraded_reason = f"High load ({', '.join(reasons)}); throttling preview & non-critical FPS"
            else:
                if (
                    cpu <= self.cpu_recover_threshold
                    and mem <= self.mem_recover_threshold
                    and (now - self.last_state_change >= self.hysteresis_seconds)
                ):
                    self.degraded = False
                    self.degraded_reason = None
                    self.last_state_change = now
                    self._throttle_factor = 1.0

            return {
                "preset": self.active_preset,
                "degraded": self.degraded,
                "degraded_reason": self.degraded_reason,
                "throttle_factor": self._throttle_factor,
                "cpu_percent": round(cpu, 1),
                "memory_percent": round(mem, 1),
                "active_cameras": active_cameras,
                "presets": {k: asdict(v) for k, v in PRESETS.items()},
            }

    def effective_preview_fps(self, requested_fps: int) -> int:
        preset = self.get_preset()
        base = min(requested_fps, preset.preview_fps)
        return max(4, int(base * self._throttle_factor))

    def effective_detect_fps(self, requested_fps: int) -> int:
        preset = self.get_preset()
        # Cap detection FPS to keep CPU responsive while preserving entrance accuracy
        base = min(requested_fps, preset.detect_fps)
        return max(3, int(base * self._throttle_factor))


performance_manager = PerformanceManager()

