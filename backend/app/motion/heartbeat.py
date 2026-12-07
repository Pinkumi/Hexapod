"""Latido para el watchdog externo (`scripts/motion_watchdog.py`).

El PCA9685 conserva el último pulso si el proceso muere. Mientras haya salida
física activa, el controlador escribe cada 200 ms su PID y la hora. Si el latido
envejece y el proceso ya no existe, el watchdog externo toma la sesión I²C (el
flock quedó libre) y pone FULL_OFF en ambos chips.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time


class Heartbeat:
    def __init__(self, path: Path, period=.2, wall=time.time):
        self.path, self.period, self.wall = Path(path), period, wall
        self.last = -1e9
        self.active = False

    def beat(self, now, physical_active):
        if now - self.last < self.period and physical_active == self.active:
            return
        self.last, self.active = now, physical_active
        self._write(physical_active)

    def _write(self, physical_active):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(pid=os.getpid(), time=self.wall(), physical_active=physical_active)))
            temporary.replace(self.path)
        except OSError:
            pass  # el latido ausente se interpreta como fallo por el watchdog externo

    def close(self):
        self._write(False)
