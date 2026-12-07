"""Planificador de posturas, marcha de una pata por vez y acciones.

Cada acción se planifica completa y se valida en muestras densas (IK + límites +
margen del centro de masa) antes de ejecutarse. Si cualquier muestra falla, la
acción entera se rechaza y el robot no se mueve. Elegir otra trayectoria válida
(por ejemplo, menos altura de paso) no es recortar ángulos: la postura sigue
siendo exactamente la calculada.

Marcha (por ciclo): seis segmentos; en cada uno vuela UNA pata (cinco apoyadas)
mientras el cuerpo avanza 1/6 del ciclo. La traslación no gira el cuerpo; el
giro es un parámetro independiente.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .config import JOINT_TYPES, MotionConfig
from .kinematics import Kinematics, MotionRejected, support_margin

DIRECTIONS = {
    'adelante': 0, 'adelante_izquierda': 45, 'izquierda': 90, 'atras_izquierda': 135,
    'atras': 180, 'atras_derecha': -135, 'derecha': -90, 'adelante_derecha': -45,
}
# Marcha de una pata por vez: de atrás hacia adelante en cada lado.
WAVE_ORDER = (5, 4, 3, 0, 1, 2)
FRONT_LEGS = (2, 3)  # patas 3 y 4: la cabeza está entre ellas
SAMPLES = 64
RAMP = .25                     # fracción de aceleración del perfil temporal
PEAK_VELOCITY = 1 / (1 - RAMP)  # velocidad pico normalizada
PEAK_ACCEL = PEAK_VELOCITY * math.pi / (2 * RAMP)


def smooth(u):
    u = min(1.0, max(0.0, u))
    return u * u * u * (10 + u * (-15 + 6 * u))


def profile(u):
    """Trapecio con rampas cosenoidales: velocidad y aceleración nulas en los extremos."""
    u = min(1.0, max(0.0, u))
    if u > 1 - RAMP:
        return 1 - profile(1 - u)
    if u < RAMP:
        return PEAK_VELOCITY / 2 * (u - RAMP / math.pi * math.sin(math.pi * u / RAMP))
    return PEAK_VELOCITY * (RAMP / 2 + u - RAMP)


def lerp(a, b, s):
    return tuple(p + (q - p) * s for p, q in zip(a, b))


def bump(s):
    """Altura relativa del pie en vuelo: sube, se mantiene y baja."""
    return smooth(s / .25) if s < .25 else smooth((1 - s) / .25) if s > .75 else 1.0


@dataclass
class Segment:
    start: list
    end: list
    duration: float
    label: str
    swing: int | None = None    # pata en el aire durante el segmento
    lift: float = 0.0
    min_margin: float = math.inf

    def feet(self, s):
        feet = [lerp(a, b, s) for a, b in zip(self.start, self.end)]
        if self.swing is not None:
            a, b = self.start[self.swing], self.end[self.swing]
            h = smooth((s - .25) / .5)
            x, y, z = lerp(a, b, h)
            feet[self.swing] = (x, y, z + self.lift * bump(s))
        return feet

    table: list = field(default_factory=list)   # (fracción de recorrido articular, s)

    def path_parameter(self, q):
        """Convierte fracción del recorrido articular en parámetro geométrico s."""
        table = self.table
        if not table:
            return q
        for (q0, s0), (q1, s1) in zip(table, table[1:]):
            if q <= q1:
                return s0 if q1 - q0 < 1e-12 else s0 + (s1 - s0) * (q - q0) / (q1 - q0)
        return 1.0

    def at(self, elapsed):
        u = min(1.0, max(0.0, elapsed / self.duration))
        return self.feet(self.path_parameter(profile(u))), u >= 1.0

    @property
    def ends_airborne(self):
        """Al terminar el segmento queda algún pie levantado (por ejemplo, durante el saludo)."""
        ground = min(p[2] for p in self.end)
        return any(p[2] > ground + 2 for p in self.end)

    @property
    def starts_airborne(self):
        ground = min(p[2] for p in self.start)
        return any(p[2] > ground + 2 for p in self.start)


@dataclass
class Plan:
    name: str
    segments: list = field(default_factory=list)
    end_posture: str = 'DE_PIE'
    body_dz: float = 0.0
    note: str = ''
    end_feet: list | None = None
    direction_deg: float | None = None

    @property
    def duration(self):
        return sum(s.duration for s in self.segments)

    def summary(self):
        margins = [s.min_margin for s in self.segments if math.isfinite(s.min_margin)]
        return dict(name=self.name, segments=len(self.segments), duration_s=round(self.duration, 2),
                    min_support_margin_mm=round(min(margins), 1) if margins else None, note=self.note)


def _rigid(f, d, psi):
    """Cuerpo tras la fracción f del ciclo: rotación f·psi y traslación f·d."""
    a = math.radians(psi * f)
    return math.cos(a), math.sin(a), d[0] * f, d[1] * f


def _to_body(t, p):
    c, s, tx, ty = t
    x, y = p[0] - tx, p[1] - ty
    return (c * x + s * y, -s * x + c * y, p[2])


def _to_world(t, p):
    c, s, tx, ty = t
    return (c * p[0] - s * p[1] + tx, s * p[0] + c * p[1] + ty, p[2])


class Planner:
    def __init__(self, kin: Kinematics, config: MotionConfig, limits):
        self.kin, self.config, self.limits = kin, config, limits

    @property
    def m(self):
        return self.config.motion

    def speed_dps(self, factor=None):
        factor = self.m.speed_factor if factor is None else factor
        return self.m.max_speed_dps * min(1.0, max(.1, factor))

    def neutral(self, body_dz=0.0):
        return self.kin.stand_feet(z=self.m.stand_z_mm - body_dz)

    def angles(self, feet):
        return self.kin.solve(feet, self.limits)

    def margin(self, feet, lifted=()):
        return support_margin([p for i, p in enumerate(feet) if i not in lifted], self.m.com_offset_mm)

    # --- segmentos validados ------------------------------------------------
    def segment(self, start, end, label, speed, swing=None, lift=0.0, check_com=True):
        seg = Segment([tuple(p) for p in start], [tuple(p) for p in end], 1.0, label, swing, lift)
        previous, travel, min_margin = None, [0.0], math.inf
        for n in range(SAMPLES + 1):
            s = n / SAMPLES
            feet = seg.feet(s)
            try:
                angles = self.angles(feet)
            except MotionRejected as exc:
                raise MotionRejected(f'{label}: {exc}') from None
            in_air = swing is not None and 0 < n < SAMPLES
            if check_com:
                margin = self.margin(feet, {swing} if in_air else ())
                if in_air and margin < self.m.com_margin_mm:
                    raise MotionRejected(f'{label}: centro de masa a {margin:.0f} mm del borde '
                                         f'(mínimo {self.m.com_margin_mm:.0f} mm)')
                min_margin = min(min_margin, margin)
            if previous is not None:
                travel.append(travel[-1] + max(abs(angles[k] - previous[k]) for k in angles))
            previous = angles
        # Tiempo proporcional al recorrido articular: ninguna articulación supera la velocidad pico.
        total = travel[-1]
        seg.table = [(t / total if total > 1e-9 else n / SAMPLES, n / SAMPLES) for n, t in enumerate(travel)]
        seg.duration = max(.15, PEAK_VELOCITY * total / speed, math.sqrt(PEAK_ACCEL * total / self.m.max_accel_dps2))
        # Verificación fina con el perfil temporal real: si alguna articulación supera
        # la velocidad pedida (curvatura entre muestras), se alarga el segmento.
        steps, previous, peak = 4 * SAMPLES, None, 0.0
        for n in range(steps + 1):
            angles = self.kin.inverse(seg.feet(seg.path_parameter(profile(n / steps))))
            if previous is not None:
                peak = max(peak, max(abs(angles[k] - previous[k]) for k in angles) * steps / seg.duration)
            previous = angles
        if peak > speed:
            seg.duration *= peak / speed * 1.06
        seg.min_margin = min_margin
        return seg

    def _balance(self, feet, leg, speed, label):
        """Si levantar `leg` deja poco margen, desplaza el cuerpo hacia el centro del apoyo."""
        if self.margin(feet, {leg}) >= self.m.com_margin_mm + 5:
            return [], feet, (0.0, 0.0)
        support = [p for i, p in enumerate(feet) if i != leg]
        cx = sum(p[0] for p in support) / 5 - self.m.com_offset_mm[0]
        cy = sum(p[1] for p in support) / 5 - self.m.com_offset_mm[1]
        for fraction in (.25, .5, .75, 1.0):
            shift = (cx * fraction, cy * fraction)
            moved = [(p[0] - shift[0], p[1] - shift[1], p[2]) for p in feet]
            if self.margin(moved, {leg}) >= self.m.com_margin_mm + 5:
                return [self.segment(feet, moved, f'{label}: desplazar peso', speed)], moved, shift
        raise MotionRejected(f'{label}: ningún desplazamiento del cuerpo deja margen para levantar la pata {leg + 1}')

    def _lifts(self):
        lift = self.m.lift_mm
        options = [lift] + [v for v in range(int(lift) - 5, 14, -5) if v < lift]
        return options

    # --- marcha --------------------------------------------------------------
    def cycle(self, feet, body_dz, direction_deg=0.0, length=None, turn_deg=0.0, speed=None, label='paso'):
        """Ciclo completo: el cuerpo se traslada `length` mm en `direction_deg` y gira `turn_deg`."""
        length = self.m.step_mm if length is None else length
        if not 0 <= length <= 30:
            raise MotionRejected('Largo de paso fuera de 0–30 mm')
        if abs(turn_deg) > 10:
            raise MotionRejected('Giro por ciclo mayor que 10°')
        errors = []
        for lift in self._lifts():
            try:
                plan = self._cycle(feet, body_dz, direction_deg, length, turn_deg, speed or self.speed_dps(), label, lift)
                if lift != self.m.lift_mm:
                    plan.note = f'Altura de paso reducida a {lift} mm para respetar límites'
                return plan
            except MotionRejected as exc:
                errors.append(str(exc))
        raise MotionRejected(errors[0])

    def _cycle(self, feet, body_dz, direction_deg, length, turn_deg, speed, label, lift):
        a = math.radians(direction_deg)
        d = (length * math.cos(a), length * math.sin(a))
        neutral = self.neutral(body_dz)
        final = _rigid(1, d, turn_deg)
        backwards = length > 1e-6 and math.cos(a) < -1e-6
        order = tuple(reversed(WAVE_ORDER)) if backwards else WAVE_ORDER
        plan = Plan(label, body_dz=body_dz, direction_deg=direction_deg)
        current = [tuple(p) for p in feet]
        for k, leg in enumerate(order):
            here, nxt = _rigid(k / 6, d, turn_deg), _rigid((k + 1) / 6, d, turn_deg)
            pre, current, shift = self._balance(current, leg, speed, label)
            plan.segments += pre
            # Pies apoyados: el cuerpo avanza 1/6. Pata en vuelo: va a su destino final.
            target = [(_to_body(nxt, _to_world(here, (p[0] + shift[0], p[1] + shift[1], p[2]))))
                      for p in current]
            target = [(p[0] - shift[0], p[1] - shift[1], p[2]) for p in target]
            goal = _to_body(nxt, _to_world(final, neutral[leg]))
            target[leg] = (goal[0] - shift[0], goal[1] - shift[1], goal[2])
            plan.segments.append(self.segment(current, target, f'{label}: pata {leg + 1} ({k + 1}/6)', speed,
                                              swing=leg, lift=lift))
            current = target
            if shift != (0.0, 0.0):
                back = [(p[0] + shift[0], p[1] + shift[1], p[2]) for p in current]
                plan.segments.append(self.segment(current, back, f'{label}: devolver peso', speed))
                current = back
        plan.end_feet = current
        return plan

    def _repeat(self, plan, feet, body_dz, cycles, **kwargs):
        """Ciclos repetidos: desde la postura neutral todos los ciclos son idénticos."""
        current, repeated = feet, None
        for n in range(cycles):
            at_neutral = all(math.dist(a, b) < 1e-6 for a, b in zip(current, self.neutral(body_dz)))
            if at_neutral and repeated is not None:
                part = repeated
            else:
                part = self.cycle(current, body_dz, **kwargs)
                if at_neutral:
                    repeated = part
            plan.segments += part.segments
            plan.note = part.note or plan.note
            current = part.end_feet
        plan.end_feet = current
        return plan

    def steps(self, feet, body_dz, direction_deg, length=None, cycles=1, speed=None):
        plan = Plan(f'paso {direction_deg:+.0f}°', body_dz=body_dz, direction_deg=direction_deg)
        return self._repeat(plan, feet, body_dz, cycles, direction_deg=direction_deg, length=length,
                            turn_deg=0.0, speed=speed, label='paso')

    def turn(self, feet, body_dz, degrees, speed=None):
        if not math.isfinite(degrees) or not 0 < abs(degrees) <= 180:
            raise MotionRejected('Giro fuera de ±180°')
        cycles = max(1, math.ceil(abs(degrees) / self.m.turn_per_cycle_deg - 1e-9))
        plan = Plan(f'girar {degrees:+.0f}°', body_dz=body_dz,
                    note='Giro aproximado: sin medición absoluta de rumbo')
        note = plan.note
        self._repeat(plan, feet, body_dz, cycles, direction_deg=0, length=0, turn_deg=degrees / cycles,
                     speed=speed, label='giro')
        plan.note = note if not plan.note or plan.note == note else note + '. ' + plan.note
        return plan

    # --- posturas y acciones ---------------------------------------------------
    def body_height(self, feet, body_dz, target_dz, speed=None):
        limit = self.m.body_dz_limit_mm
        if not -limit - 1e-9 <= target_dz <= limit + 1e-9:
            raise MotionRejected(f'Altura del cuerpo fuera de ±{limit:.0f} mm')
        end = [(p[0], p[1], p[2] - (target_dz - body_dz)) for p in feet]
        plan = Plan('subir' if target_dz > body_dz else 'bajar', body_dz=target_dz)
        plan.segments.append(self.segment(feet, end, f'altura {target_dz:+.0f} mm', speed or self.speed_dps()))
        plan.end_feet = end
        return plan

    def recenter(self, feet, body_dz, speed=None):
        """Lleva cada pie a la postura neutral, una pata por vez."""
        speed = speed or self.speed_dps()
        neutral = self.neutral(body_dz)
        plan = Plan('recentrar', body_dz=body_dz)
        current = [tuple(p) for p in feet]
        # Primero se nivela la altura del apoyo sin levantar patas.
        level = [(p[0], p[1], n[2]) for p, n in zip(current, neutral)]
        if any(abs(p[2] - n[2]) > .5 for p, n in zip(current, neutral)):
            plan.segments.append(self.segment(current, level, 'recentrar: nivelar', speed))
            current = level
        for leg in WAVE_ORDER:
            if math.dist(current[leg], neutral[leg]) < .5:
                continue
            pre, current, shift = self._balance(current, leg, speed, 'recentrar')
            target = list(current)
            target[leg] = (neutral[leg][0] - shift[0], neutral[leg][1] - shift[1], neutral[leg][2])
            plan.segments += pre + [self.segment(current, target, f'recentrar pata {leg + 1}', speed,
                                                 swing=leg, lift=min(15, self.m.lift_mm))]
            current = target
            if shift != (0.0, 0.0):
                back = [(p[0] + shift[0], p[1] + shift[1], p[2]) for p in current]
                plan.segments.append(self.segment(current, back, 'recentrar: devolver peso', speed))
                current = back
        plan.end_feet = current
        return plan

    def dance(self, feet, body_dz, cycles=2, amplitude=10.0, speed=None):
        speed = speed or self.speed_dps(min(self.m.speed_factor, .4))
        limit = self.m.body_dz_limit_mm
        plan = Plan('bailar', body_dz=body_dz)
        current, level = feet, body_dz
        for target in [min(limit, body_dz + amplitude), max(-limit, body_dz - amplitude)] * cycles + [body_dz]:
            part = self.body_height(current, level, target, speed)
            plan.segments += part.segments
            current, level = part.end_feet, target
        plan.end_feet = current
        return plan

    def shift_weight(self, feet, body_dz, direction_deg=0.0, distance=15.0, speed=None):
        speed = speed or self.speed_dps()
        a = math.radians(direction_deg)
        moved = [(p[0] - distance * math.cos(a), p[1] - distance * math.sin(a), p[2]) for p in feet]
        plan = Plan('desplazar peso', body_dz=body_dz)
        plan.segments = [self.segment(feet, moved, 'desplazar peso', speed),
                         self.segment(moved, feet, 'volver al centro', speed)]
        plan.end_feet = [tuple(p) for p in feet]
        return plan

    def lift_leg(self, feet, body_dz, leg, height=None, speed=None):
        if leg not in range(6):
            raise MotionRejected('Pata inválida')
        speed = speed or self.speed_dps()
        pre, shifted, shift = self._balance(feet, leg, speed, 'levantar pata')
        plan = Plan(f'levantar pata {leg + 1}', body_dz=body_dz)
        plan.segments = pre + [self.segment(shifted, shifted, f'levantar y apoyar pata {leg + 1}', speed,
                                            swing=leg, lift=self.m.lift_mm if height is None else height)]
        if shift != (0.0, 0.0):
            plan.segments.append(self.segment(shifted, feet, 'devolver peso', speed))
        plan.end_feet = [tuple(p) for p in feet]
        return plan

    def wave(self, feet, body_dz, leg=2, repetitions=3, swing_deg=12.0, speed=None):
        """Saludo: levanta una pata delantera y mueve su coxa; las otras cinco apoyadas."""
        if leg not in FRONT_LEGS:
            raise MotionRejected('El saludo usa una pata delantera (3 o 4)')
        if not 2 <= repetitions <= 3:
            raise MotionRejected('El saludo repite 2 o 3 veces')
        speed = speed or self.speed_dps(min(self.m.speed_factor, .5))
        r0, _, z0 = self.kin.hips[leg].to_leg(*feet[leg])
        last = None
        for lift in (45, 40, 35, 30, 25, 20):
            for reach in (r0 + 20, r0 + 10, r0, r0 - 10):
                try:
                    return self._wave(feet, body_dz, leg, reach, z0 + lift, lift, repetitions, swing_deg, speed)
                except MotionRejected as exc:
                    last = exc
        raise MotionRejected(f'El saludo no cabe en los límites: {last}')

    def _wave(self, feet, body_dz, leg, reach, z, lift, repetitions, swing_deg, speed):
        hip = self.kin.hips[leg]
        pre, shifted, shift = self._balance(feet, leg, speed, 'saludo')
        t0 = hip.to_leg(*shifted[leg])[1]
        def pose(angle):
            p = list(shifted)
            a = math.radians(angle)
            p[leg] = hip.to_body(reach * math.cos(a), reach * math.sin(a) + t0, z)
            return p
        plan = Plan('saludar', body_dz=body_dz, note=f'Pata {leg + 1}, elevación {lift} mm')
        plan.segments = list(pre)
        plan.segments.append(self._lifted(shifted, pose(0), leg, 'saludo: levantar', speed))
        current = pose(0)
        for _ in range(repetitions):
            for angle in (swing_deg, -swing_deg):
                plan.segments.append(self._lifted(current, pose(angle), leg, 'saludo: mover coxa', speed))
                current = pose(angle)
        plan.segments.append(self._lifted(current, pose(0), leg, 'saludo: centrar', speed))
        plan.segments.append(self._lifted(pose(0), shifted, leg, 'saludo: apoyar', speed))
        if shift != (0.0, 0.0):
            plan.segments.append(self.segment(shifted, feet, 'saludo: devolver peso', speed))
        plan.end_feet = [tuple(p) for p in feet]
        return plan

    def land(self, start, target, speed=None):
        """Aterrizaje directo de la pata levantada hacia su apoyo (usado por STOP)."""
        ground = min(p[2] for p in start)
        lifted = [i for i, p in enumerate(start) if p[2] > ground + 2]
        if len(lifted) != 1:
            raise MotionRejected('Aterrizaje: se esperaba una sola pata en el aire')
        return [self._lifted(start, target, lifted[0], 'STOP: apoyar pata', speed or self.speed_dps())]

    def _lifted(self, start, end, leg, label, speed):
        """Segmento lineal con una pata ya en el aire: se valida el margen en todas las muestras."""
        seg = self.segment(start, end, label, speed)
        for n in range(SAMPLES + 1):
            margin = self.margin(seg.feet(n / SAMPLES), {leg})
            if margin < self.m.com_margin_mm:
                raise MotionRejected(f'{label}: centro de masa a {margin:.0f} mm del borde')
            seg.min_margin = min(seg.min_margin, margin)
        return seg

    # --- piso ---------------------------------------------------------------
    def floor_feet(self, r):
        return self.kin.stand_feet(r=r, z=-self.m.floor_hip_height_mm)

    def stand_up_options(self):
        """Secuencia para levantarse desde el piso que quepa en los límites.

        Prueba radios de apoyo y tres trayectorias (recta, vertical→horizontal,
        horizontal→vertical); devuelve la de mayor margen a los límites.
        """
        stand = self.neutral(0)
        best, last = None, None
        for r in range(int(self.m.stand_r_mm), 236, 4):
            floor = self.floor_feet(r)
            try:
                self.angles(floor)
            except MotionRejected as exc:
                last = f'apoyo a {r} mm: {exc}'
                continue
            mid_v = self.kin.stand_feet(r=r, z=self.m.stand_z_mm)
            mid_h = self.kin.stand_feet(r=self.m.stand_r_mm, z=-self.m.floor_hip_height_mm)
            for name, path in (('recta', [(floor, stand)]), ('vertical+horizontal', [(floor, mid_v), (mid_v, stand)]),
                               ('horizontal+vertical', [(floor, mid_h), (mid_h, stand)])):
                try:
                    segments = [self.segment(a, b, f'levantarse ({name})', self.speed_dps(.4), check_com=False)
                                for a, b in path]
                except MotionRejected as exc:
                    last = f'apoyo a {r} mm, {name}: {exc}'
                    continue
                score = self._limit_margin(path)
                if best is None or score > best[0]:
                    best = (score, r, name, segments, floor)
        if best is None:
            raise MotionRejected('Levantarse desde el piso no cabe en los límites. Último motivo: ' + str(last))
        return best

    def _limit_margin(self, path):
        worst = math.inf
        for a, b in path:
            for n in range(SAMPLES + 1):
                for name, value in self.angles([lerp(p, q, n / SAMPLES) for p, q in zip(a, b)]).items():
                    low, high = self.limits(name)
                    worst = min(worst, value - low, high - value)
        return worst

    def stand_up(self, feet, speed=None):
        """Desde el piso: coloca cada pata en su apoyo (cuerpo apoyado) y luego empuja."""
        score, r, name, segments, floor = self.stand_up_options()
        speed = speed or self.speed_dps(.4)
        plan = Plan('levantarse', note=f'Apoyo a {r} mm, trayectoria {name}, margen mínimo {score:.1f}°')
        current = [tuple(p) for p in feet]
        for leg in WAVE_ORDER:
            if math.dist(current[leg], floor[leg]) < .5:
                continue
            target = list(current)
            target[leg] = floor[leg]
            plan.segments.append(self.segment(current, target, f'preparar pata {leg + 1}', speed, swing=leg,
                                              lift=15, check_com=False))
            current = target
        plan.segments += segments
        plan.end_feet = self.neutral(0)
        return plan

    def sit_down(self, feet, body_dz, speed=None):
        """Agacharse hasta el piso por la trayectoria inversa a levantarse."""
        speed = speed or self.speed_dps(min(self.m.speed_factor, .4))
        plan = Plan('agacharse', end_posture='PISO')
        current = [tuple(p) for p in feet]
        if abs(body_dz) > 1e-6:
            part = self.body_height(current, body_dz, 0, speed)
            plan.segments += part.segments
            current = part.end_feet
        part = self.recenter(current, 0, speed)
        plan.segments += part.segments
        _, r, name, segments, floor = self.stand_up_options()
        for seg in reversed(segments):
            plan.segments.append(self.segment(seg.end, seg.start, 'agacharse', speed, check_com=False))
        plan.end_feet = floor
        plan.note = f'Hasta el piso por la trayectoria {name}, apoyo a {r} mm'
        return plan

    def direct(self, feet, target, label, end_posture='DE_PIE', speed=None):
        """Trayectoria recta con las seis patas apoyadas (terminar de levantarse/agacharse)."""
        plan = Plan(label, end_posture=end_posture)
        plan.segments = [self.segment(feet, target, label, speed or self.speed_dps(.4), check_com=False)]
        plan.end_feet = [tuple(p) for p in target]
        return plan

    def joint_names(self, leg):
        return [f'leg{leg + 1}_{j}' for j in JOINT_TYPES]
