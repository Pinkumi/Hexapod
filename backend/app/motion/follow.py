"""Seguimiento de una persona fijada por su ID temporal. Solo pide movimientos al controlador.

- La cabeza apunta a la persona; el cuerpo se traslada hacia donde apunta el pan,
  sin girar (girar el cuerpo es una opción apagada al inicio).
- Se detiene a 1 m: distancia por tamaño en imagen (calibrada) y por ultrasónico
  cuando la cabeza apunta a la persona; basta que una indique menos de 1 m.
- Llegar, perder a la persona, identidad dudosa, quedarse sin salida o visión
  lenta (> 700 ms o < 4 FPS sostenidos) → INACTIVO. Volver a seguir exige el botón.
"""
from __future__ import annotations

import math


def iou(a, b):
    ax, ay, aw, ah = a['x'], a['y'], a['width'], a['height']
    bx, by, bw, bh = b['x'], b['y'], b['width'], b['height']
    w = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    h = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = w * h
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


class Follower:
    def __init__(self, robot):
        self.robot = robot
        self.active = False
        self.paused = False
        self.target_id = None
        self.reason = None
        self.lost_since = None
        self.box = None
        self.distance_image = self.distance_ultra = None
        self.bearing = None
        self.vision = {}
        self.last_seen = None
        self.cropped = False

    @property
    def params(self):
        return self.robot.config.follow

    # --- salud de la visión ----------------------------------------------------
    def vision_problem(self, vision):
        p = self.params
        if not vision or not vision.get('enabled') or vision.get('error'):
            return 'Visión apagada o con error'
        age = vision.get('age_seconds')
        if age is None or age > p.max_detection_age_s:
            return f'Detección vieja ({"—" if age is None else round(age * 1000)} ms > {p.max_detection_age_s * 1000:.0f} ms)'
        fps = vision.get('fps_sustained', vision.get('fps', 0)) or 0
        if fps < p.min_fps:
            return f'Visión lenta: {fps:.1f} FPS sostenidos (< {p.min_fps:.0f})'
        return None

    def people(self, vision):
        return [d for d in (vision or {}).get('detections', []) if d.get('class') == 'person' and d.get('id') is not None]

    # --- órdenes ---------------------------------------------------------------
    def start(self, vision, selected_id=None):
        r = self.robot
        if self.robot.physical and not self.params.distance_calibrated:
            raise ValueError('Calibra la distancia por tamaño de persona antes de seguir en modo físico')
        problem = self.vision_problem(vision)
        if problem:
            raise ValueError(f'No se puede seguir: {problem}')
        people = self.people(vision)
        if not people:
            raise ValueError('No hay personas detectadas')
        width = vision['frame_size'][0]
        if selected_id is not None:
            chosen = next((p for p in people if p['id'] == selected_id), None)
            if chosen is None:
                raise ValueError('La persona seleccionada ya no se ve')
        else:
            chosen = min(people, key=lambda p: abs(p['center']['x'] - width / 2))
        self.active, self.paused, self.target_id = True, False, chosen['id']
        self.reason, self.lost_since, self.box, self.last_seen = None, None, chosen['box'], r.clock()
        r.state = r.State.SIGUIENDO
        r.log(f'Seguimiento de persona ID {self.target_id}')

    def cancel(self, reason=None):
        if not self.active:
            return
        self.active = self.paused = False
        self.reason = reason or self.reason or 'Seguimiento cancelado'

    def finish(self, reason):
        """Termina el seguimiento: STOP (apoya la pata) y queda INACTIVO."""
        r = self.robot
        self.reason = reason
        self.active = self.paused = False
        if r.executor.busy:
            r.executor.request_stop(r.planner.land)
        r.stop_reason = reason
        if r.state in (r.State.SIGUIENDO, r.State.PAUSADO_PALMA, r.State.EVITANDO):
            r.state = r.State.INACTIVO
        r.log(f'Seguimiento terminado: {reason}')

    def pause(self):
        r = self.robot
        if not self.active or self.paused:
            return
        self.paused = True
        if r.executor.busy:
            r.executor.request_stop(r.planner.land)
        r.state = r.State.PAUSADO_PALMA
        r.stop_reason = 'Palma abierta: pausa'
        r.log('Palma abierta: seguimiento en pausa')

    def resume(self, vision):
        r = self.robot
        if not self.active or not self.paused:
            raise ValueError('No hay seguimiento en pausa')
        if self.find(vision) is None:
            raise ValueError('La persona fijada ya no se ve')
        self.paused = False
        r.state = r.State.SIGUIENDO
        r.log('Seguimiento reanudado con la misma persona')

    def find(self, vision):
        return next((p for p in self.people(vision) if p['id'] == self.target_id), None)

    def target_visible(self, vision):
        return self.find(vision) is not None

    # --- ciclo -------------------------------------------------------------------
    def tick(self, now, vision):
        self.vision = vision or {}
        if not self.active:
            return
        r = self.robot
        problem = self.vision_problem(vision)
        if problem:
            return self.finish(problem)
        target = self.find(vision)
        if target is None:
            self.lost_since = self.lost_since or now
            if now - self.lost_since >= self.params.lost_seconds:
                return self.finish(f'Persona ID {self.target_id} perdida')
            return
        self.lost_since, self.box, self.last_seen = None, target['box'], now
        for other in self.people(vision):
            if other['id'] != self.target_id and iou(other['box'], target['box']) > self.params.doubtful_iou:
                return self.finish('Identidad dudosa: otra persona se superpone')
        if r.avoidance.active:
            return  # la cabeza la maneja la evasión mientras explora
        self._aim_head(target, vision['frame_size'])
        if self._arrived(target, vision['frame_size'], now):
            return
        if not self.paused and not r.executor.busy and r.state == r.State.SIGUIENDO:
            self._step(now)

    def _aim_head(self, target, size):
        r, p = self.robot, self.params
        width, height = size
        ex = (target['center']['x'] - width / 2) / (width / 2)
        # Mirar la parte alta del cuerpo para que el ultrasónico apunte al torso.
        ey = (target['box']['y'] + target['box']['height'] * .3 - height / 2) / (height / 2)
        ex = 0 if abs(ex) < p.head_dead_zone else ex
        ey = 0 if abs(ey) < p.head_dead_zone else ey
        # En simulación la cámara real no gira con la cabeza: el rumbo se mide desde el frente.
        camera_pan = r.head['head_pan'] - 90 if r.physical else 0.0
        camera_tilt = r.head['head_tilt'] - 90 if r.physical else 0.0
        self.bearing = camera_pan - ex * p.camera_hfov_deg / 2   # positivo = izquierda del robot
        elevation = camera_tilt - ey * p.camera_vfov_deg / 2
        r.set_head(90 + self.bearing, 90 + elevation)

    def _arrived(self, target, size, now):
        r, p = self.robot, self.params
        box = target['box']
        cropped = box['y'] <= 2 or box['y'] + box['height'] >= size[1] - 2
        if cropped:
            # Altura recortada no sirve; el ancho con un supuesto pequeño da una distancia conservadora.
            self.distance_image = p.focal_px * p.person_width_mm / max(1.0, box['width']) / 1000
        else:
            self.distance_image = p.focal_px * p.person_height_mm / max(1.0, box['height']) / 1000
        self.cropped = cropped
        aligned = abs(r.head['head_pan'] - r.head_target['head_pan']) < p.ultrasonic_align_deg and \
            r.limits('head_pan')[0] < 90 + (self.bearing or 0) < r.limits('head_pan')[1]
        cm, _ = r.ultra.reading(now)
        self.distance_ultra = cm / 100 if aligned and cm is not None else None
        obstacle_cm = r.config.obstacle.stop_cm
        if cm is not None and aligned and cm < obstacle_cm and self.distance_image > 1.5 * p.stop_distance_m:
            # Muy cerca por ultrasónico pero la persona está lejos en la imagen: es un obstáculo.
            self.distance_ultra = None
            if r.executor.busy:
                r.executor.request_stop(r.planner.land)
            r.stop_reason = f'Obstáculo a {cm:.0f} cm en el camino'
            r.avoidance.blocked(self.bearing or 0.0, following=True)
            return True
        near = [d for d in (self.distance_image, self.distance_ultra) if d is not None and d < p.stop_distance_m]
        if near:
            self.finish(f'Llegó a {min(near):.2f} m de la persona (objetivo {p.stop_distance_m:.1f} m)')
            return True
        return False

    def _step(self, now):
        r, p = self.robot, self.params
        bearing = self.bearing or 0.0
        low, high = r.limits('head_pan')
        turn = 0.0
        if p.body_turn and abs(bearing) > p.body_turn_threshold_deg:
            turn = math.copysign(min(abs(bearing), r.config.motion.turn_per_cycle_deg), bearing)
            direction, length = 0.0, 0.0
        else:
            direction = round(bearing / 5) * 5
            info = r.direction_info(direction)
            length = info['length']
            if info['seen']:
                cm, reason = r.ultra.reading(now)
                if cm is not None and cm < r.config.obstacle.stop_cm and self.distance_ultra is None:
                    if r.avoidance:
                        return r.avoidance.blocked(direction, following=True)
                    return self.finish(f'Obstáculo a {cm:.0f} cm')
        plan = r.cached_cycle(direction, length, turn, None if r.at_neutral() else r.feet)
        if plan is None:
            return  # se calcula en segundo plano
        ok, reason = r.battery.can_start(now)
        if not ok:
            return self.finish(reason)
        r.executor.start(plan, now)
        r.battery.motion_started()
        r.current = dict(name='Seguir persona', plan=plan.summary())
        if turn:
            r.log(f'Seguimiento: girar cuerpo {turn:+.0f}°')

    def status(self, now):
        return dict(active=self.active, paused=self.paused, target_id=self.target_id, reason=self.reason,
                    bearing_deg=None if self.bearing is None else round(self.bearing, 1),
                    distance_image_m=None if self.distance_image is None else round(self.distance_image, 2),
                    distance_ultrasonic_m=None if self.distance_ultra is None else round(self.distance_ultra, 2),
                    distance_calibrated=self.params.distance_calibrated, body_turn=self.params.body_turn,
                    image_estimate='ancho (persona recortada)' if self.cropped else 'altura',
                    stop_distance_m=self.params.stop_distance_m,
                    vision_problem=self.vision_problem(self.vision) if self.vision else 'Sin datos de visión',
                    lost_for_s=None if self.lost_since is None else round(now - self.lost_since, 2))

    def calibrate_distance(self, vision, distance_m):
        """Persona de pie a una distancia medida: ajusta la focal efectiva."""
        if not 1 <= distance_m <= 6:
            raise ValueError('Distancia de calibración entre 1 y 6 m')
        people = self.people(vision)
        if self.target_id is not None:
            people = [p for p in people if p['id'] == self.target_id] or people
        if len(people) != 1:
            raise ValueError('Calibra con exactamente una persona visible, de pie y completa en la imagen')
        box, height = people[0]['box'], vision['frame_size'][1]
        if box['y'] <= 2 or box['y'] + box['height'] >= height - 2:
            raise ValueError('La persona debe verse completa (cabeza y pies)')
        return distance_m * 1000 * box['height'] / self.params.person_height_mm
