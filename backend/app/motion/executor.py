"""Ejecuta planes validados en el tiempo. STOP termina de apoyar la pata levantada."""
from __future__ import annotations

import copy


class Executor:
    def __init__(self):
        self.plan = None
        self.index = 0
        self.started = 0.0
        self.stopping = False
        self.feet = None

    @property
    def busy(self):
        return self.plan is not None

    @property
    def segment(self):
        return self.plan.segments[self.index] if self.plan and self.index < len(self.plan.segments) else None

    def start(self, plan, now):
        if self.busy:
            raise ValueError('Ya hay un movimiento en curso')
        if not plan.segments:
            return
        own = copy.copy(plan)
        own.segments = list(plan.segments)  # el plan del llamador no se modifica
        self.plan, self.index, self.started, self.stopping = own, 0, now, False

    def append(self, plan):
        """Encadena otro plan (marcha continua) si no se pidió STOP."""
        if self.plan is None or self.stopping:
            return False
        self.plan.segments = self.plan.segments + plan.segments
        self.plan.end_feet, self.plan.body_dz = plan.end_feet, plan.body_dz
        return True

    def remaining(self, now):
        if not self.plan:
            return 0.0
        seg = self.segment
        return max(0.0, seg.duration - (now - self.started)) + sum(s.duration for s in self.plan.segments[self.index + 1:])

    def request_stop(self, lander=None):
        """STOP: termina de apoyar la pata levantada y conserva la postura.

        Si el segmento actual deja un pie en el aire (saludo), `lander(pies, destino)`
        planifica un aterrizaje directo; si no es posible, se sigue el plan hasta el
        primer final de segmento con todos los pies apoyados.
        """
        if not self.plan:
            return
        self.stopping = True
        segments = self.plan.segments
        seg = segments[self.index]
        if seg.ends_airborne:
            target = next((s.end for s in segments[self.index + 1:] if not s.ends_airborne), None)
            if lander and target is not None:
                try:
                    self.plan.segments = segments[:self.index + 1] + list(lander(seg.end, target))
                    return
                except ValueError:
                    pass
        keep = self.index
        while keep < len(segments) - 1 and segments[keep].ends_airborne:
            keep += 1
        self.plan.segments = segments[:keep + 1]

    def airborne(self, now):
        seg = self.segment
        if seg is None:
            return False
        elapsed = now - self.started
        return seg.swing is not None and 0 < elapsed < seg.duration or seg.starts_airborne or seg.ends_airborne

    def tick(self, now):
        """Devuelve (pies, plan_terminado). Pies None si no hay movimiento."""
        if not self.plan:
            return None, False
        while True:
            seg = self.segment
            feet, done = seg.at(now - self.started)
            if not done:
                self.feet = feet
                return feet, False
            self.started += seg.duration
            self.index += 1
            if self.index >= len(self.plan.segments):
                self.feet = feet
                self.plan = None
                return feet, True

    def clear(self):
        self.plan = None
        self.stopping = False
