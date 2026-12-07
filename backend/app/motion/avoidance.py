"""Obstáculos con el ultrasónico de la cabeza (solo ve hacia donde apunta la cabeza).

Antes de avanzar en una dirección que la cabeza puede mirar, la apunta, espera a
que se asiente y exige una mediana válida y fresca. A menos del umbral:
STOP, mirar a ambos lados dentro del rango de pan y medir.
- Manual: muestra las direcciones libres y espera la orden; no se mueve solo.
- Siguiendo: como máximo 2 pasos laterales hacia el lado más libre y vuelve a
  medir; sin salida → INACTIVO.
Atrás y a los costados son «zona no vista»: pasos cortos, nunca presentados como seguros.
"""
from __future__ import annotations

FREE_MARGIN_CM = 15


class Avoidance:
    def __init__(self, robot):
        self.robot = robot
        self.phase = None           # 'pending' | 'scan' | 'lateral' | 'remeasure'
        self.pending = None
        self.scan = None
        self.result = None
        self.following = False
        self.lateral_steps = 0
        self.direction = 0.0
        self.deadline = 0.0

    @property
    def active(self):
        return self.phase is not None

    @property
    def params(self):
        return self.robot.config.obstacle

    def cancel(self):
        self.phase, self.pending, self.scan = None, None, None

    # --- antes de iniciar --------------------------------------------------------
    def settled_at(self, pan, now):
        r = self.robot
        return abs(r.head['head_pan'] - pan) < 1 and abs(r.head_target['head_pan'] - pan) < 1 and \
            now - r.head_still_since >= self.params.head_settle_s

    def check_start(self, angle, info):
        """'go' si se puede iniciar ya; 'wait' si hay que apuntar la cabeza. Lanza ValueError si no."""
        if not info['seen']:
            return 'go'
        r, now = self.robot, self.robot.clock()
        if self.settled_at(info['head_pan'], now):
            cm, reason = r.ultra.reading(now)
            if cm is None:
                raise ValueError(f'No hay distancia válida en la dirección de avance: {reason}')
            if cm < self.params.stop_cm:
                self.blocked(angle, following=False)
                raise ValueError(f'Obstáculo a {cm:.0f} cm: mirando a los lados')
            return 'go'
        r.set_head(info['head_pan'], None)
        return 'wait'

    def queue(self, plan, description, manual):
        r = self.robot
        self.phase = 'pending'
        self.pending = dict(plan=plan, description=description, manual=manual, pan=r.direction_info(manual['angle'])['head_pan'])
        self.deadline = r.clock() + 3.0
        r.state = r.State.MANUAL
        r.manual = manual
        r.log(f'{description}: apuntando la cabeza para medir antes de avanzar')

    # --- bloqueo y exploración ----------------------------------------------------
    def blocked(self, direction, following):
        r = self.robot
        low, high = r.limits('head_pan')
        self.phase, self.following, self.direction = 'scan', following, direction
        # Mira a la derecha (pan mínimo) y a la izquierda (pan máximo); luego vuelve al frente.
        self.scan = dict(targets=[('derecha', low), ('izquierda', high)], index=0, readings={}, since=r.clock())
        r.state = r.State.EVITANDO
        r.log('Obstáculo: mirando a ambos lados')
        return None

    def tick(self, now):
        r = self.robot
        if self.phase == 'pending':
            return self._pending(now)
        if self.phase == 'scan':
            return self._scan(now)
        if self.phase == 'lateral':
            if not r.executor.busy:
                self.phase = 'remeasure'
                self.deadline = now + 3.0
                r.set_head(90 + self.direction, None)
            return
        if self.phase == 'remeasure':
            return self._remeasure(now)
        self._monitor(now)

    def _pending(self, now):
        r, p = self.robot, self.pending
        if r.manual is None or r.state != r.State.MANUAL:
            return self.cancel()
        if now > self.deadline:
            self.cancel()
            r.stop('Sin lectura ultrasónica válida en la dirección de avance')
            return
        if not self.settled_at(p['pan'], now):
            return
        cm, reason = r.ultra.reading(now)
        if cm is None:
            return  # sigue esperando hasta el plazo
        if cm < self.params.stop_cm:
            r.manual = None
            r.stop_reason = f'Obstáculo a {cm:.0f} cm'
            return self.blocked(p['manual']['angle'], following=False)
        self.cancel()
        try:
            r._require_can_move()
            r._start(p['plan'], r.State.MANUAL, p['description'])
            r.manual = p['manual']
        except ValueError as exc:
            r.stop(str(exc))

    def _scan(self, now):
        r, scan = self.robot, self.scan
        if r.executor.busy:
            return  # primero termina de apoyar
        if scan['index'] < len(scan['targets']):
            side, pan = scan['targets'][scan['index']]
            r.set_head(pan, None)
            if not self.settled_at(pan, now):
                scan['since'] = now
                return
            cm, _ = r.ultra.reading(now)
            if cm is None and now - scan['since'] < 1.5:
                return
            scan['readings'][side] = None if cm is None else round(cm, 1)
            scan['index'] += 1
            scan['since'] = now
            return
        r.set_head(90 + self.direction if self.following else 90, None)
        free = {side: cm for side, cm in scan['readings'].items() if cm is not None and cm > self.params.stop_cm + FREE_MARGIN_CM}
        self.result = dict(readings=scan['readings'], free=sorted(free, key=lambda s: -free[s]), time=now,
                           note='Mediciones en diagonal: el pan no alcanza a mirar de lado. Costados y atrás: zona no vista.')
        self.scan = None
        if not self.following:
            self.phase = None
            r.state = r.State.INACTIVO if r.armed else r.State.DESARMADO
            r.log('Obstáculo: direcciones libres ' + (', '.join(self.result['free']) or 'ninguna') + '. Espera tu orden')
            return
        if not free or self.lateral_steps >= self.params.max_lateral_steps:
            self.phase = None
            return r.follow.finish('Sin salida: obstáculo y sin lado libre' if not free else
                                   f'Sin salida tras {self.lateral_steps} pasos laterales')
        self._lateral(self.result['free'][0])

    def _lateral(self, side):
        r = self.robot
        direction = 90.0 if side == 'izquierda' else -90.0
        info = r.direction_info(direction)
        plan = r.cached_cycle(direction, info['length'], 0.0, None if r.at_neutral() else r.feet)
        if plan is None:
            self.phase = 'scan'           # reintenta cuando el ciclo esté planificado
            self.scan = dict(targets=[], index=0, readings=self.result['readings'], since=r.clock())
            return
        self.lateral_steps += 1
        r.executor.start(plan, r.clock())
        r.battery.motion_started()
        r.current = dict(name=f'Evitar: paso lateral {self.lateral_steps} hacia la {side} (zona no vista)', plan=plan.summary())
        self.phase = 'lateral'
        r.log(r.current['name'])

    def _remeasure(self, now):
        r = self.robot
        pan = r.head_target['head_pan']
        if now > self.deadline:
            self.phase = None
            return r.follow.finish('Sin lectura válida al volver a medir')
        if not self.settled_at(pan, now):
            return
        cm, _ = r.ultra.reading(now)
        if cm is None:
            return
        if cm < self.params.stop_cm:
            return self.blocked(self.direction, following=True)
        self.phase = None
        self.lateral_steps = 0
        r.state = r.State.SIGUIENDO
        r.log(f'Frente libre ({cm:.0f} cm): sigue el seguimiento')

    def _monitor(self, now):
        """Durante la marcha en una dirección vista: STOP si aparece un obstáculo cerca."""
        r = self.robot
        if not r.executor.busy or r.executor.stopping:
            return
        if r.manual and r.manual.get('seen'):
            direction, following = r.manual['angle'], False
        elif r.follow.active and r.state == r.State.SIGUIENDO:
            direction, following = r.follow.bearing or 0.0, True
            if r.follow.distance_ultra is not None:
                return  # el ultrasónico está midiendo a la persona: la parada a 1 m la decide el seguimiento
        else:
            return
        info = r.direction_info(direction)
        if not info['seen'] or not self.settled_at(r.head_target['head_pan'], now):
            return
        cm, _ = r.ultra.reading(now)
        if cm is not None and cm < self.params.stop_cm:
            r.executor.request_stop(r.planner.land)
            r.manual = None
            r.stop_reason = f'Obstáculo a {cm:.0f} cm'
            r.log(r.stop_reason)
            self.blocked(direction, following)

    def status(self, now):
        return dict(phase=self.phase, result=self.result, lateral_steps=self.lateral_steps,
                    stop_cm=self.params.stop_cm,
                    scanning=None if not self.scan else dict(index=self.scan['index'], readings=self.scan['readings']))
