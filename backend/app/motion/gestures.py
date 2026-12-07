"""Gestos por geometría de los 21 puntos de MediaPipe (no hay clasificador de gestos incluido).

Dirección: la imagen NO está en espejo (Picamera2 sin volteo, panel sin espejo).
Un dedo que apunta hacia la derecha de la imagen apunta hacia la derecha del
robot. Si la persona, de frente al robot, apunta a SU derecha, el dedo va hacia la
izquierda de la imagen y el robot se mueve a SU izquierda, como pide el plan.
"""
from __future__ import annotations

import math

LABELS = {
    'PALMA': '✋ Palma abierta', 'OK': '👌 OK', 'VICTORIA': '✌️ Victoria',
    'DERECHA': '👉 Apunta a la derecha (imagen)', 'IZQUIERDA': '👈 Apunta a la izquierda (imagen)',
    'ABAJO': '👇 Apunta abajo', 'ARRIBA': '☝️ Apunta arriba',
}
FINGERS = ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))  # MCP, PIP, punta


def _dist(a, b):
    return math.sqrt(sum((a[k] - b[k]) ** 2 for k in ('x', 'y', 'z')))


def classify(points, world, confidence, min_confidence=.8, frame_size=(640, 480)):
    """Devuelve una etiqueta o None. `points` normalizados en imagen; `world` en metros."""
    if len(points) != 21 or len(world) != 21 or confidence < min_confidence:
        return None
    w = world
    scale = _dist(w[5], w[17])
    if scale < 1e-5:
        return None

    def extended(mcp, pip, tip):
        return _dist(w[tip], w[0]) > 1.15 * _dist(w[pip], w[0]) and _dist(w[tip], w[mcp]) > .9 * scale

    def folded(mcp, pip, tip):
        return _dist(w[tip], w[0]) < 1.0 * _dist(w[pip], w[0])

    ext = [extended(*f) for f in FINGERS]
    fold = [folded(*f) for f in FINGERS]
    pinch = _dist(w[4], w[8]) / scale
    thumb_out = _dist(w[4], w[5]) / scale > .75 and _dist(w[4], w[17]) / scale > 1.4
    if all(ext) and thumb_out and pinch > .7:
        return 'PALMA'
    if all(ext[1:]) and pinch < .3:
        return 'OK'
    if ext[0] and ext[1] and fold[2] and fold[3]:
        return 'VICTORIA'
    if ext[0] and fold[1] and fold[2] and fold[3]:
        # Dirección del índice en la imagen (píxeles, sin espejo).
        width, height = frame_size
        dx = (points[8]['x'] - points[5]['x']) * width
        dy = (points[8]['y'] - points[5]['y']) * height
        if abs(dx) > 1.5 * abs(dy):
            return 'DERECHA' if dx > 0 else 'IZQUIERDA'
        if abs(dy) > 1.5 * abs(dx):
            return 'ABAJO' if dy > 0 else 'ARRIBA'
    return None


class GestureFilter:
    """Gesto estable: ✋ 300 ms, el resto 600 ms, con ≥ 2 fotogramas nuevos.

    Cada gesto se ejecuta una vez; para otro hay que retirar la mano 1,5 s.
    """

    def __init__(self, params):
        self.params = params
        self.label = None
        self.since = None
        self.frames = 0
        self.last_frame = None
        self.latched = False
        self.absent_since = None

    def update(self, now, label, hand_present, frame_stamp):
        p = self.params
        if not hand_present:
            self.absent_since = self.absent_since if self.absent_since is not None else now
            if self.latched and now - self.absent_since >= p.rearm_s:
                self.latched = False
            self.label, self.since, self.frames = None, None, 0
            return None
        self.absent_since = None
        if frame_stamp == self.last_frame:
            return None  # mismo fotograma: no cuenta dos veces
        self.last_frame = frame_stamp
        if label != self.label:
            self.label, self.since, self.frames = label, now, 1
            return None
        self.frames += 1
        if label is None or self.latched:
            return None
        hold = p.palm_hold_s if label == 'PALMA' else p.other_hold_s
        if self.frames >= p.min_frames and now - self.since >= hold:
            self.latched = True
            return label
        return None

    def progress(self, now):
        if self.label is None or self.since is None:
            return None
        hold = self.params.palm_hold_s if self.label == 'PALMA' else self.params.other_hold_s
        return dict(label=self.label, held_s=round(now - self.since, 2), needed_s=hold, frames=self.frames,
                    latched=self.latched)


def hand_owner(hand, people, frame_size, target_id):
    """'target', 'other' o None (no se puede asociar). Usa la muñeca y el centro de la mano."""
    width, height = frame_size
    points = [(hand['points'][i]['x'] * width, hand['points'][i]['y'] * height) for i in (0, 9)]
    owners = set()
    for person in people:
        b = person['box']
        mx, my = b['width'] * .15, b['height'] * .1
        if all(b['x'] - mx <= x <= b['x'] + b['width'] + mx and b['y'] - my <= y <= b['y'] + b['height'] + my
               for x, y in points):
            owners.add(person.get('id'))
    if len(owners) != 1:
        return None
    return 'target' if target_id in owners else 'other'


class GestureEngine:
    """Traduce gestos confirmados en peticiones al controlador según el estado."""

    def __init__(self, robot):
        self.robot = robot
        self.filter = GestureFilter(robot.config.gestures)
        self.last = None
        self.ignored = None

    def tick(self, now, hands, vision):
        r = self.robot
        self.filter.params = r.config.gestures
        if not hands or not hands.get('enabled') or hands.get('age_seconds') is None or hands['age_seconds'] > .8:
            self.filter.update(now, None, False, None)
            return
        hand_list = hands.get('hands') or []
        if not hand_list:
            self.filter.update(now, None, False, hands.get('frame_timestamp'))
            return
        hand = max(hand_list, key=lambda h: h.get('confidence', 0))
        label = hand.get('gesture')
        confirmed = self.filter.update(now, label, True, hands.get('frame_timestamp'))
        if confirmed:
            self.dispatch(now, confirmed, hand, vision)

    def dispatch(self, now, label, hand, vision):
        r = self.robot
        following = r.state in (r.State.SIGUIENDO, r.State.PAUSADO_PALMA)
        if following:
            people = [d for d in (vision or {}).get('detections', []) if d.get('class') == 'person']
            owner = hand_owner(hand, people, (vision or {}).get('frame_size') or (640, 480), r.follow.target_id) \
                if vision and vision.get('frame_size') else None
            if owner == 'other' or (owner is None and label != 'PALMA'):
                self.ignored = dict(label=label, time=now, reason='No es de la persona fijada' if owner else 'Mano sin asociar: solo se acepta ✋')
                return
        self.last = dict(label=LABELS[label], code=label, time=now, result=None)
        try:
            self.last['result'] = self.act(now, label, vision)
        except ValueError as exc:
            self.last['result'] = f'Ignorado: {exc}'
        r.log(f'Gesto {LABELS[label]}: {self.last["result"]}')

    def act(self, now, label, vision):
        r = self.robot
        if not r.armed or r.emergency or r.state == r.State.BLOQUEADO:
            raise ValueError('robot desarmado o bloqueado')
        if not r.owner or now >= r.owner_expires:
            raise ValueError('sin cliente web que supervise')
        state = r.state
        if label == 'PALMA':
            if state != r.State.SIGUIENDO:
                raise ValueError('✋ solo vale siguiendo')
            r.follow.pause()
            return 'Pausa (PAUSADO_PALMA)'
        if label == 'OK':
            if state != r.State.PAUSADO_PALMA:
                raise ValueError('👌 solo vale en pausa por palma')
            r.follow.resume(vision)
            return 'Reanuda con la misma persona'
        if label == 'VICTORIA':
            if state not in (r.State.SIGUIENDO, r.State.PAUSADO_PALMA, r.State.INACTIVO):
                raise ValueError('✌️ vale siguiendo, en pausa o inactivo')
            if r.follow.active:
                r.follow.finish('✌️: detener y saludar')
            r.gesture_action('saludar', {'leg': 3})
            return 'Detener, saludar y quedar INACTIVO'
        if state != r.State.INACTIVO or r.moving:
            raise ValueError('ese gesto solo vale en INACTIVO y quieto')
        if label in ('DERECHA', 'IZQUIERDA'):
            r.gesture_step('derecha' if label == 'DERECHA' else 'izquierda')
            return 'Un paso hacia ' + ('la derecha' if label == 'DERECHA' else 'la izquierda') + ' del robot'
        if label in ('ABAJO', 'ARRIBA'):
            r.gesture_action('bajar' if label == 'ABAJO' else 'subir', {})
            return 'Bajar un poco' if label == 'ABAJO' else 'Subir un poco'
        raise ValueError('gesto desconocido')

    def status(self, now):
        return dict(last=self.last if self.last and now - self.last['time'] < 8 else None,
                    candidate=self.filter.progress(now), ignored=self.ignored if self.ignored and now - self.ignored['time'] < 4 else None)
