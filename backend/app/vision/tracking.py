"""Seguimiento visual con objetivos angulares solo simulados para el cuello."""
from __future__ import annotations

import math
import time

class TemporalIds:
    """Asociación por clase y centro con puerta espacial; no identifica personas."""
    def __init__(self):
        self.tracks = {}
        self.next_id = 1

    def assign(self, detections, size, now=None):
        now = time.monotonic() if now is None else now
        self.tracks = {i:t for i,t in self.tracks.items() if now-t['seen'] < 2}
        unused = set(self.tracks)
        for d in detections:
            point = (d['center']['x'], d['center']['y'])
            candidates = [(math.dist(point,t['point']),i) for i,t in self.tracks.items()
                          if i in unused and t['class']==d['class']]
            distance, identity = min(candidates, default=(float('inf'),None))
            if distance > math.hypot(*size)*.18:
                identity = self.next_id; self.next_id += 1
            unused.discard(identity)
            self.tracks[identity] = {'point':point, 'class':d['class'], 'seen':now}
            d['id'] = identity
        return detections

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
        self.target_id = None
        self._updated = time.monotonic()
        self.dead_zone = .06
        self.speed_deg_s = 20.

    def select(self, target_class: str, center: dict, frame_size: tuple[int, int], target_id=None) -> None:
        self.target_class = target_class
        self.target_center = (float(center["x"]), float(center["y"]))
        self.frame_size = frame_size
        self.enabled = True
        self.state = "TRACKING"
        self.lost_since = None
        self.target_id = target_id
        self._updated = time.monotonic()

    def stop(self) -> None:
        self.enabled = False
        self.target_class = None
        self.target_center = None
        self.lost_since = None
        self.state = "IDLE"
        self.target_id = None

    def update(self, detections: list[dict], frame_size: tuple[int, int]) -> None:
        if not self.enabled or not self.target_class: return
        self.frame_size = frame_size
        width, height = frame_size
        now = time.monotonic()
        dt = min(.5, max(0, now-self._updated))
        self._updated = now
        candidates = [d for d in detections if d["class"] == self.target_class and
                      (self.target_id is None or d.get('id') == self.target_id)]
        if candidates and self.target_center:
            chosen = min(candidates, key=lambda d: math.dist((d["center"]["x"], d["center"]["y"]), self.target_center))
            cx, cy = float(chosen["center"]["x"]), float(chosen["center"]["y"])
            max_jump = math.hypot(width, height) * .35
            if math.dist((cx, cy), self.target_center) <= max_jump:
                error_x = (cx - width / 2) / (width / 2)
                error_y = (cy - height / 2) / (height / 2)
                if abs(error_x) < self.dead_zone: error_x = 0
                if abs(error_y) < self.dead_zone: error_y = 0
                step = self.speed_deg_s * dt
                self.pan = max(-40., min(40., self.pan + max(-step,min(step,-error_x*25*dt))))
                self.tilt = max(-20., min(35., self.tilt + max(-step,min(step,error_y*20*dt))))
                self.target_center = (cx, cy)
                self.lost_since = None
                self.state = "TRACKING"
                return
        if self.lost_since is None: self.lost_since = time.monotonic()
        self.state = "TARGET_LOST" if now - self.lost_since < 3 else "RETURNING_NEUTRAL"
        if self.state == 'RETURNING_NEUTRAL':
            step = self.speed_deg_s * dt
            self.pan += max(-step,min(step,-self.pan))
            self.tilt += max(-step,min(step,-self.tilt))

    def status(self) -> dict:
        return {"enabled": self.enabled, "state": self.state, "class": self.target_class, 'id':self.target_id,
                "center": ({"x": self.target_center[0], "y": self.target_center[1]} if self.target_center else None),
                "pan_deg": round(self.pan, 1), "tilt_deg": round(self.tilt, 1),
                "actuators": "SIMULATED", "limits_deg": {"pan": [-40,40], "tilt": [-20,35]}}
