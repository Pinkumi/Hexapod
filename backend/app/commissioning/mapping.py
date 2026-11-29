from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, model_validator
import json
import os
from ..robotics.servos import LEG_CHANNELS
from ..robotics.drivers import channel_address


class ServoMapping(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    name: str
    leg: int | None = Field(default=None, ge=1, le=6)
    joint: str = Field(min_length=1, max_length=40)
    connector: str = Field(default='', max_length=100)
    address: int = Field(ge=0x40, le=0x41)
    channel: int = Field(ge=0, le=15)
    inverted: bool = False
    offset: float = Field(default=0, ge=-10, le=10)
    reference_angle: float | None = Field(default=None, ge=0, le=180)
    reference_us: float | None = Field(default=None, ge=500, le=2500)
    us_per_degree: float = Field(default=10, ge=1, le=20)
    minimum: float | None = Field(default=None, ge=0, le=180)
    maximum: float | None = Field(default=None, ge=0, le=180)
    pulse_min: float = Field(default=1000, ge=500, le=2500)
    pulse_max: float = Field(default=2000, ge=500, le=2500)
    max_velocity: float = Field(default=5, gt=0, le=10)
    max_acceleration: float = Field(default=10, gt=0, le=30)
    mapping_checked: bool = False
    reference_checked: bool = False
    calibration: str = 'PENDING'
    physical_status: str = 'SIN PROBAR'
    last_result: str | None = None

    @model_validator(mode='after')
    def validate_limits(self):
        if self.pulse_min >= self.pulse_max:
            raise ValueError('Límites de pulso inconsistentes')
        if self.reference_checked:
            self.require_ready()
        return self

    def require_ready(self):
        if not self.mapping_checked or None in (self.reference_angle, self.reference_us, self.minimum, self.maximum):
            raise ValueError('Faltan mapeo inspeccionado, referencia mecánica/pulso y límites')
        if not self.minimum <= self.reference_angle <= self.maximum or self.minimum == self.maximum:
            raise ValueError('Referencia fuera de límites')
        self.pulse(self.minimum)
        self.pulse(self.maximum)

    def pulse(self, angle):
        if None in (self.reference_angle, self.reference_us, self.minimum, self.maximum):
            raise ValueError('No hay referencia: nunca se presume 90°')
        if not self.minimum <= angle <= self.maximum:
            raise ValueError('Ángulo fuera del recorrido aprobado')
        pulse = self.reference_us + (angle-self.reference_angle+self.offset)*self.us_per_degree*(-1 if self.inverted else 1)
        if not self.pulse_min <= pulse <= self.pulse_max:
            raise ValueError('Pulso fuera de límites')
        return pulse


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    with temp.open('w') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)


class MappingStore:
    def __init__(self, path):
        self.path = Path(path)
        self.error = None
        self.servos = {}
        for leg, channels in enumerate(LEG_CHANNELS, 1):
            for joint, logical in zip(('coxa', 'femur', 'tibia'), channels):
                address, channel = channel_address(logical)
                name = f'leg{leg}_{joint}'
                self.servos[name] = ServoMapping(name=name, leg=leg, joint=joint, address=address, channel=channel,
                                                connector=f'Referencia lógica {logical}; confirmar cableado')
        for channel, axis in enumerate(('pan', 'tilt')):
            name = f'head_{axis}'
            self.servos[name] = ServoMapping(name=name, joint=axis, address=0x41, channel=channel,
                                            connector='SERVO trasero junto a CTRL; eje sin confirmar')
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text())
                if data['scope'] != 'physical-individual' or data['schema'] != 1:
                    raise ValueError('Ámbito o esquema incorrecto')
                loaded = {k: ServoMapping(**v) for k, v in data['servos'].items()}
                if set(loaded) != set(self.servos) or any(k != v.name for k, v in loaded.items()):
                    raise ValueError('Se necesitan exactamente los 20 nombres de canal')
                self.check_unique(loaded)
                self.servos = loaded
                # Un reinicio nunca representa una prueba todavía en ejecución.
                for servo in self.servos.values():
                    if servo.physical_status == 'EN PRUEBA':
                        servo.physical_status = 'SIN PROBAR'
                        servo.last_result = 'Prueba interrumpida; confirmar salida PWM retenida antes de continuar'
            except (ValueError, KeyError, TypeError, OSError) as exc:
                self.error = str(exc)

    @staticmethod
    def check_unique(servos):
        channels = [(s.address, s.channel) for s in servos.values()]
        if len(set(channels)) != len(channels):
            raise ValueError('Dos articulaciones no pueden compartir dirección/canal')

    def save(self):
        atomic_json(self.path, dict(schema=1, scope='physical-individual', servos={n:s.model_dump() for n,s in self.servos.items()}))

    def update(self, name, changes):
        forbidden = {'name', 'physical_status', 'calibration', 'last_result'}
        if name not in self.servos or set(changes) & forbidden:
            raise ValueError('No se puede editar identificación de registro ni resultados físicos')
        current = self.servos[name]
        candidate = ServoMapping(**(current.model_dump() | changes | dict(physical_status='SIN PROBAR', calibration='PENDING', last_result=None)))
        proposed = self.servos | {name:candidate}
        self.check_unique(proposed)
        self.servos = proposed
        try:
            self.save()
        except OSError:
            self.servos[name] = current
            raise
        self.error = None
        return candidate
