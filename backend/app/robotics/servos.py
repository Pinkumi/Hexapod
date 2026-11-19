"""Calibración persistente y trayectorias acotadas; ángulos comandados, no medidos."""
from dataclasses import dataclass, asdict, replace
import json
import math
import os
from pathlib import Path
from .drivers import channel_address

LEG_CHANNELS = ((15, 14, 13), (12, 11, 10), (9, 8, 31), (22, 23, 27), (19, 20, 21), (16, 17, 18))


@dataclass
class Servo:
    name: str
    logical: int
    leg: int | None = None
    joint: str = ''
    neutral: float = 90
    minimum: float = 60
    maximum: float = 120
    inverted: bool = False
    offset: float = 0
    max_velocity: float = 20
    max_acceleration: float = 60
    calibrated: bool = False
    identified: bool = False
    pulse_min: float = 1000
    pulse_max: float = 2000
    last_commanded: float | None = None

    def validate(self):
        values = [self.neutral, self.minimum, self.maximum, self.offset, self.max_velocity,
                  self.max_acceleration, self.pulse_min, self.pulse_max]
        if not all(math.isfinite(x) for x in values):
            raise ValueError('Valores no finitos')
        if not 0 <= self.minimum <= self.neutral <= self.maximum <= 180 or self.minimum == self.maximum:
            raise ValueError('Centro y límites inconsistentes')
        if not 0 < self.max_velocity <= 60 or not 0 < self.max_acceleration <= 180:
            raise ValueError('Velocidad/aceleración fuera de límites iniciales')
        if not 500 <= self.pulse_min < self.pulse_max <= 2500:
            raise ValueError('Límites de pulso inválidos')
        if self.calibrated and not self.identified:
            raise ValueError('Identifica el servo antes de marcarlo calibrado')
        self.pulse(self.minimum)
        self.pulse(self.maximum)

    def pulse(self, angle):
        if not math.isfinite(angle) or not self.minimum <= angle <= self.maximum:
            raise ValueError(f'{self.name}: ángulo fuera de límites calibrados')
        physical = (180-angle if self.inverted else angle) + self.offset
        if not 0 <= physical <= 180:
            raise ValueError('Offset/inversión excede recorrido')
        return self.pulse_min + physical/180*(self.pulse_max-self.pulse_min)

    def state(self):
        address, channel = channel_address(self.logical)
        return dict(asdict(self), address=hex(address), channel=channel, position_measured=None)


class Calibration:
    def __init__(self, path):
        self.path = Path(path)
        self.servos = {f'leg{leg}_{joint}': Servo(f'leg{leg}_{joint}', logical, leg, joint)
                       for leg, channels in enumerate(LEG_CHANNELS, 1)
                       for joint, logical in zip(('coxa', 'femur', 'tibia'), channels)}
        # Nombres provisionales: no son una confirmación de pan/tilt reales.
        self.servos.update({f'head_{axis}': Servo(f'head_{axis}', ch, joint=axis)
                            for ch, axis in enumerate(('pan', 'tilt'))})
        self.error = None
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text())
                if data['schema'] != 1 or data['scope'] != 'simulation':
                    raise ValueError('Formato/ámbito de calibración incorrecto')
                for name, record in data['servos'].items():
                    self.update(name, record, persist=False)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.error = str(exc)
                for servo in self.servos.values():
                    servo.calibrated = False

    def update(self, name, changes, persist=True):
        allowed = {'neutral', 'minimum', 'maximum', 'inverted', 'offset', 'max_velocity',
                   'max_acceleration', 'calibrated', 'identified', 'pulse_min', 'pulse_max'}
        if name not in self.servos or set(changes) - allowed:
            raise ValueError('Servo o campos desconocidos')
        original = self.servos[name]
        candidate = replace(original, **changes)
        candidate.validate()
        self.servos[name] = candidate
        if persist:
            try:
                self.save()
            except OSError:
                self.servos[name] = original
                raise
        self.error = None
        return candidate

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        records = {name: {k: v for k, v in asdict(s).items()
                         if k not in ('name', 'logical', 'leg', 'joint', 'last_commanded')}
                   for name, s in self.servos.items()}
        temporary = self.path.with_suffix('.tmp')
        with temporary.open('w') as stream:
            json.dump(dict(schema=1, scope='simulation', servos=records), stream, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.path)

    def legs_ready(self):
        return all(s.calibrated and s.identified for s in self.servos.values() if s.leg)

    def state(self):
        return dict(servos=[s.state() for s in self.servos.values()], legs_ready=self.legs_ready(),
                    scope='simulation', physical_calibration_verified=False, error=self.error)


class Trajectory:
    """Quíntica con velocidad y aceleración nulas en extremos; cancelación por descarte."""
    def __init__(self, servo, start, end, now):
        servo.pulse(start)
        servo.pulse(end)
        distance = abs(end-start)
        self.duration = max(.1, 1.875*distance/servo.max_velocity,
                            math.sqrt(5.774*distance/servo.max_acceleration))
        self.start, self.end, self.time = start, end, now

    def at(self, now):
        t = min(1., max(0., (now-self.time)/self.duration))
        u = t*t*t*(10+t*(-15+6*t))
        return self.start+(self.end-self.start)*u, t >= 1


class ServoController:
    """Único emisor de PWM. El runtime v0.9 inyecta exclusivamente MemoryBus."""
    def __init__(self, calibration, pwm):
        self.calibration, self.pwm = calibration, pwm
        self.pending = {}
        self.enabled = set()
        self.error = None

    def move(self, targets, now):
        if any(name in self.pending for name in targets):
            raise ValueError('Espera a que termine la trayectoria o detenla primero')
        plans = {}
        for name, angle in targets.items():
            servo = self.calibration.servos[name]
            # Primera posición física es desconocida. No se autoriza automáticamente.
            if servo.last_commanded is None and not getattr(self.pwm.bus, 'simulated', False):
                raise ValueError('Primera posición requiere puesta en marcha individual supervisada')
            start = servo.last_commanded if servo.last_commanded is not None else servo.neutral
            plans[name] = Trajectory(servo, start, angle, now)
        if not self.pwm.ready:
            self.pwm.prepare()
        self.pending.update(plans)

    def tick(self, now):
        try:
            for name, trajectory in list(self.pending.items()):
                angle, done = trajectory.at(now)
                servo = self.calibration.servos[name]
                self.pwm.pulse(servo.logical, servo.pulse(angle))
                servo.last_commanded = angle
                self.enabled.add(name)
                if done:
                    del self.pending[name]
        except Exception as exc:
            self.error = str(exc)
            self.pending.clear()
            try:
                self.pwm.disable_all()
            finally:
                raise

    def cancel(self, disable=False):
        self.pending.clear()
        if disable and self.enabled:
            self.pwm.disable_all()
            self.enabled.clear()

    def disable(self, name):
        self.pending.pop(name, None)
        if name in self.enabled:
            self.pwm.disable(self.calibration.servos[name].logical)
            self.enabled.remove(name)


class HeadController:
    def __init__(self, servos):
        self.servos = servos

    def move(self, pan, tilt, now):
        names = ('head_pan', 'head_tilt')
        if not all(self.servos.calibration.servos[n].calibrated for n in names):
            raise ValueError('Calibra e identifica ambos ejes de cabeza')
        self.servos.move(dict(zip(names, (pan, tilt))), now)

    def track(self, x, y, now):
        c = self.servos.calibration.servos
        values = []
        for name, error in (('head_pan', x-.5), ('head_tilt', .5-y)):
            s = c[name]
            origin = s.last_commanded if s.last_commanded is not None else s.neutral
            values.append(max(s.minimum, min(s.maximum, origin+error*4)))
        self.move(*values, now)
