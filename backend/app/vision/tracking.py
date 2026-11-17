"""Seguimiento visual con objetivos angulares solo simulados para el cuello."""
from __future__ import annotations

import math
import time

class SimulatedHeadTracker:
    def __init__(self) -> None:
        self.enabled = False
        self.target_class: str | None = None
        self.target_center: tuple[float, float] | None = None
        self.frame_size = (640, 480)
        self.pan = 0.0
        self.tilt = 0.0
        self.state = "IDLE"
        self.lost_since: float | None = None
        self._alpha = .22

    def select(self, target_class: str, center: dict, frame_size: tuple[int, int]) -> None:
        self.target_class = target_class
        self.target_center = (float(center["x"]), float(center["y"]))
        self.frame_size = frame_size
        self.enabled = True
        self.state = "TRACKING"
        self.lost_since = None

    def stop(self) -> None:
        self.enabled = False
        self.target_class = None
        self.target_center = None
        self.lost_since = None
        self.state = "IDLE"

    def update(self, detections: list[dict], frame_size: tuple[int, int]) -> None:
        if not self.enabled or not self.target_class: return
        self.frame_size = frame_size
        width, height = frame_size
        candidates = [d for d in detections if d["class"] == self.target_class]
        if candidates and self.target_center:
            chosen = min(candidates, key=lambda d: math.dist((d["center"]["x"], d["center"]["y"]), self.target_center))
            cx, cy = float(chosen["center"]["x"]), float(chosen["center"]["y"])
            max_jump = math.hypot(width, height) * .35
            if math.dist((cx, cy), self.target_center) <= max_jump:
                error_x = (cx - width / 2) / (width / 2)
                error_y = (cy - height / 2) / (height / 2)
                pan_goal = max(-40.0, min(40.0, -error_x * 35.0))
                tilt_goal = max(-20.0, min(35.0, error_y * 25.0))
                self.pan += self._alpha * (pan_goal - self.pan)
                self.tilt += self._alpha * (tilt_goal - self.tilt)
                self.target_center = (cx, cy)
                self.lost_since = None
                self.state = "TRACKING"
                return
        if self.lost_since is None: self.lost_since = time.monotonic()
        self.state = "TARGET_LOST" if time.monotonic() - self.lost_since < 3 else "SEARCH_PENDING"

    def status(self) -> dict:
        return {"enabled": self.enabled, "state": self.state, "class": self.target_class,
                "center": ({"x": self.target_center[0], "y": self.target_center[1]} if self.target_center else None),
                "pan_deg": round(self.pan, 1), "tilt_deg": round(self.tilt, 1),
                "actuators": "SIMULATED", "limits_deg": {"pan": [-40,40], "tilt": [-20,35]}}
