"""Fuentes de sensores. La simulada se ajusta desde la web y siempre se etiqueta SIMULADA.

La física lee ADC/IMU por el bus de la sesión exclusiva y el ultrasónico por GPIO,
solo cuando la configuración marca cada elemento como verificado.
"""
from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field

from ..robotics.drivers import ADS7830


class SimObstacle(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    angle_deg: float = Field(ge=-180, le=180)      # respecto al frente, positivo a la izquierda
    width_deg: float = Field(default=30, gt=0, le=180)
    distance_cm: float = Field(ge=2, le=400)


class SimSensorState(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    ctrl_v: float | None = Field(default=8.0, ge=0, le=12)
    load_v: float | None = Field(default=8.0, ge=0, le=12)
    ctrl_valid: bool = True
    load_valid: bool = True
    imu_available: bool = True
    roll_deg: float = Field(default=0, ge=-90, le=90)
    pitch_deg: float = Field(default=0, ge=-90, le=90)
    ultrasonic_valid: bool = True
    free_distance_cm: float = Field(default=250, ge=2, le=400)
    obstacles: list[SimObstacle] = Field(default_factory=list, max_length=8)
    load_sag_v: float = Field(default=0, ge=0, le=3)   # caída simulada de LOAD mientras se mueve
    usb_undervoltage: bool = False                     # Raspberry por USB-C con bajo voltaje (simulado)


class SimulatedSensors:
    source = 'SIMULADO'

    def __init__(self):
        self.state = SimSensorState()

    def configure(self, state: SimSensorState):
        self.state = state

    def distance(self, direction_deg):
        cm = self.state.free_distance_cm
        for obstacle in self.state.obstacles:
            delta = (direction_deg - obstacle.angle_deg + 180) % 360 - 180
            if abs(delta) <= obstacle.width_deg / 2:
                cm = min(cm, obstacle.distance_cm)
        return cm

    def read(self, now, head_direction_deg, moving=False):
        s = self.state
        load = None if s.load_v is None else s.load_v - (s.load_sag_v if moving else 0)
        return dict(
            source=self.source,
            batteries={'ctrl': (s.ctrl_v, s.ctrl_valid), 'load': (load, s.load_valid),
                       'ctrl_usb': dict(valid=True, undervoltage=s.usb_undervoltage, throttled=int(s.usb_undervoltage))},
            imu=dict(available=s.imu_available, roll=s.roll_deg if s.imu_available else None,
                     pitch=s.pitch_deg if s.imu_available else None, timestamp=now),
            ultrasonic=dict(cm=self.distance(head_direction_deg) if s.ultrasonic_valid else None,
                            valid=s.ultrasonic_valid, timestamp=now, direction=head_direction_deg))


class PhysicalSensors:
    """Lecturas reales. Cada fuente se omite (y bloquea) si no está verificada."""
    source = 'REAL'

    def __init__(self, bus, config, imu=None, ultrasonic=None):
        self.bus, self.config = bus, config
        self.imu = imu
        self.ultrasonic = ultrasonic
        self.errors = {}
        self._batteries = None
        self._battery_time = -1.0
        self._usb = None
        self._usb_time = -10.0

    def _battery(self, spec):
        if spec is None or not self.config.battery.adc_verified:
            return None, False
        reading = ADS7830(self.bus, spec.full_scale_v).read(spec.channel)
        if not reading['valid'] or reading['voltage'] is None:
            return None, False
        return reading['voltage'] + spec.offset_v, True

    def read(self, now, head_direction_deg, moving=False):
        if now - self._battery_time >= .1:  # ADC a 10 Hz: reduce tráfico I²C
            batteries = {}
            for name in ('ctrl', 'load'):
                try:
                    batteries[name] = self._battery(getattr(self.config.battery, name))
                    self.errors.pop(name, None)
                except (OSError, ValueError) as exc:
                    batteries[name] = (None, False)
                    self.errors[name] = str(exc)
            self._batteries, self._battery_time = batteries, now
        if self.config.battery.ctrl_source == 'usb' and now - self._usb_time >= 1.0:
            self._usb, self._usb_time = read_pi_power(), now
        batteries = dict(self._batteries, ctrl_usb=self._usb)
        imu = dict(available=False, roll=None, pitch=None, timestamp=now)
        if self.imu is not None:
            try:
                sample = self.imu.read(now)
                imu = dict(available=self.config.safety.imu_calibrated, roll=sample['roll'], pitch=sample['pitch'],
                           timestamp=now, gyro_z=sample['angular_velocity_dps'][2])
                self.errors.pop('imu', None)
            except (OSError, ValueError, RuntimeError) as exc:
                self.errors['imu'] = str(exc)
        ultrasonic = dict(cm=None, valid=False, timestamp=now, direction=head_direction_deg)
        if self.ultrasonic is not None:
            try:
                sample = self.ultrasonic.read(now, head_direction_deg)
                ultrasonic = dict(cm=sample['cm'], valid=sample['status'] == 'VALID', timestamp=now,
                                  direction=head_direction_deg)
            except (OSError, RuntimeError) as exc:
                self.errors['ultrasonic'] = str(exc)
        return dict(source=self.source, batteries=batteries, imu=imu, ultrasonic=ultrasonic,
                    errors=dict(self.errors))


def read_pi_power():
    """Bajo voltaje de la Raspberry (bit 0 de get_throttled = bajo voltaje ahora). Inválido si falla."""
    import re
    import subprocess
    try:
        out = subprocess.run(['vcgencmd', 'get_throttled'], capture_output=True, text=True, timeout=.5, check=True).stdout
        match = re.fullmatch(r'throttled=0x([0-9a-fA-F]+)\s*', out)
        if match is None:
            return dict(valid=False, error='Respuesta get_throttled desconocida')
        bits = int(match[1], 16)
        return dict(valid=True, undervoltage=bool(bits & 0x1), since_boot=bool(bits & 0x10000), throttled=bits)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return dict(valid=False, error=str(exc))


def finite_or_none(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None
