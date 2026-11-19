"""Clasificador geométrico sobre landmarks MediaPipe, no categorías nativas.
Reglas conservadoras pendientes de validar físicamente con variedad de manos.
"""
import math


def candidates(points, confidence, front=False):
    if len(points) != 21 or confidence < .8:
        return set()
    def dist(a, b):
        return math.sqrt(sum((points[a][k]-points[b][k])**2 for k in ('x', 'y', 'z')))
    scale = dist(5, 17)
    if scale < 1e-5:
        return set()
    extended = [dist(tip, 0) > 1.15*dist(pip, 0) and dist(tip, pip) > .35*scale
                for pip, tip in ((6, 8), (10, 12), (14, 16), (18, 20))]
    folded = [dist(tip, 0) < .95*dist(pip, 0) for pip, tip in ((6, 8), (10, 12), (14, 16), (18, 20))]
    pinch = dist(4, 8)/scale
    result = set()
    if all(folded) and dist(4, 9)/scale < 1.2:
        result.add('FIST')
    if all(extended) and front and pinch > .65:
        result.add('OPEN_PALM')
    if all(extended[1:]) and not extended[0] and pinch < .25:
        result.add('OK')
    return result


class GestureFilter:
    def __init__(self):
        self.current = None
        self.since = self.last = None
        self.count = 0
        self.confirmed = None

    def update(self, labels, stamp):
        # Fist tiene prioridad. Una mezcla palma/OK nunca autoriza caminar.
        label = 'FIST' if 'FIST' in labels else next(iter(labels)) if len(labels) == 1 else None
        if self.last is not None and stamp <= self.last:
            return self.confirmed
        if label != self.current or self.last is None or stamp-self.last > .45:
            self.current, self.since, self.count, self.confirmed = label, stamp, 0, None
        self.last = stamp
        self.count += 1
        if label is None:
            self.confirmed = None
        elif self.count >= (2 if label == 'FIST' else 4) and stamp-self.since >= (.15 if label == 'FIST' else .6):
            self.confirmed = label
        return self.confirmed

    def value(self, now):
        return self.confirmed if self.last is not None and 0 <= now-self.last < .6 else None
