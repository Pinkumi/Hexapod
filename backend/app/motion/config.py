"""Configuración persistente del movimiento (config/local.motion.json, ignorado por Git).

Todo valor que el plan marca como «por validar» arranca en su opción segura:
signos sin calibrar, montajes de tibia sin confirmar, límites nuevos sin aprobar,
ADC sin verificar y distancia de seguimiento sin calibrar. Mientras falte algo,
el modo físico de patas queda bloqueado (ver `physical_blockers`).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

LEG_NAMES = tuple(f'leg{n}' for n in range(1, 7))
JOINT_TYPES = ('coxa', 'femur', 'tibia')
LEG_JOINTS = tuple(f'{leg}_{joint}' for leg in LEG_NAMES for joint in JOINT_TYPES)
HEAD_JOINTS = ('head_pan', 'head_tilt')
ALL_JOINTS = LEG_JOINTS + HEAD_JOINTS

# Canales lógicos del plan (0–15 → 0x41, 16–31 → 0x40).
LOGICAL_CHANNELS = {
    'leg1_coxa': 15, 'leg1_femur': 14, 'leg1_tibia': 13,
    'leg2_coxa': 12, 'leg2_femur': 11, 'leg2_tibia': 10,
    'leg3_coxa': 9, 'leg3_femur': 8, 'leg3_tibia': 31,
    'leg4_coxa': 22, 'leg4_femur': 23, 'leg4_tibia': 27,
    'leg5_coxa': 19, 'leg5_femur': 20, 'leg5_tibia': 21,
    'leg6_coxa': 16, 'leg6_femur': 17, 'leg6_tibia': 18,
    'head_pan': 29, 'head_tilt': 28,
}

PHI_TIBIA_PRESETS = {'original': 113.0, 'actual': 154.0, 'recomendado': 110.8}
# Montajes con PHI mayor exigen tibias cercanas a 0° al caminar: nunca se confirman.
PHI_TIBIA_MAX_CONFIRMABLE = 125.0
# Límites geométricos propuestos para el montaje recomendado (simulación).
PROPOSED_LIMITS = {'coxa': (65.0, 115.0), 'femur': (80.0, 135.0), 'tibia': (35.0, 100.0)}
# Límites actuales del banco (ángulo de servo). En físico mandan hasta aprobar los nuevos.
CURRENT_SERVO_LIMITS = (50.0, 120.0)


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, validate_assignment=True)


class Geometry(Strict):
    coxa_mm: float = Field(default=51, gt=0, le=200)
    femur_mm: float = Field(default=65, gt=0, le=300)
    tibia_mm: float = Field(default=121, gt=0, le=300)
    femur_offset_deg: float = Field(default=104, ge=0, le=180)
    # Cadera (X hacia la cabeza, Y a la izquierda) y dirección radial por pata.
    hips: list[tuple[float, float, float]] = Field(default_factory=lambda: [
        (-110.4, 58.4, 135.0), (0.0, 90.8, 90.0), (110.4, 58.4, 45.0),
        (110.4, -58.4, -45.0), (0.0, -90.8, -90.0), (-110.4, -58.4, -135.0)])

    @model_validator(mode='after')
    def six_legs(self):
        if len(self.hips) != 6:
            raise ValueError('Se requieren seis caderas')
        return self


class LegMount(Strict):
    phi_tibia: float = Field(default=PHI_TIBIA_PRESETS['recomendado'], ge=60, le=180)
    mount: Literal['original', 'actual', 'recomendado', 'medido'] = 'recomendado'
    confirmed: bool = False


class JointCalibration(Strict):
    # sign: +1/−1 relaciona ángulo geométrico y ángulo de servo. None = sin calibrar.
    sign: Literal[1, -1] | None = None
    trim_deg: float = Field(default=0, ge=-15, le=15)
    us_per_degree: float = Field(default=10, ge=5, le=15)
    pulse_at_90_us: float = Field(default=1500, ge=1000, le=2000)
    pulse_min_us: float = Field(default=1000, ge=500, le=2500)
    pulse_max_us: float = Field(default=2000, ge=500, le=2500)
    servo_min_deg: float = Field(default=CURRENT_SERVO_LIMITS[0], ge=0, le=180)
    servo_max_deg: float = Field(default=CURRENT_SERVO_LIMITS[1], ge=0, le=180)
    geo_min_deg: float = Field(default=0, ge=0, le=180)
    geo_max_deg: float = Field(default=180, ge=0, le=180)
    new_limits_approved: bool = False
    confirmed: bool = False

    @model_validator(mode='after')
    def consistent(self):
        if self.pulse_min_us >= self.pulse_max_us:
            raise ValueError('Pulso mínimo debe ser menor que el máximo')
        if self.servo_min_deg >= self.servo_max_deg or self.geo_min_deg >= self.geo_max_deg:
            raise ValueError('Límites inconsistentes')
        if self.confirmed and self.sign is None:
            raise ValueError('No se puede confirmar una articulación sin signo')
        return self

    def servo_angle(self, geometric: float) -> float:
        sign = self.sign if self.sign is not None else 1
        return 90 + sign * (geometric - 90) + self.trim_deg

    def pulse(self, geometric: float) -> float:
        return self.pulse_at_90_us + (self.servo_angle(geometric) - 90) * self.us_per_degree


class MotionParams(Strict):
    max_speed_dps: float = Field(default=30, gt=0, le=30)
    max_accel_dps2: float = Field(default=120, gt=0, le=240)
    speed_factor: float = Field(default=.5, ge=.1, le=1)
    step_mm: float = Field(default=20, ge=5, le=30)
    unseen_step_mm: float = Field(default=10, ge=2, le=15)
    lift_mm: float = Field(default=25, ge=10, le=40)
    body_dz_limit_mm: float = Field(default=15, ge=0, le=15)
    body_dz_increment_mm: float = Field(default=5, ge=1, le=15)
    turn_per_cycle_deg: float = Field(default=5, ge=1, le=10)
    stand_r_mm: float = Field(default=116, ge=80, le=200)
    stand_z_mm: float = Field(default=-121, ge=-180, le=-60)
    com_margin_mm: float = Field(default=30, ge=10, le=100)
    com_offset_mm: tuple[float, float] = (0.0, 0.0)
    floor_hip_height_mm: float = Field(default=40, ge=10, le=100)
    tripod_enabled: Literal[False] = False
    control_hz: float = Field(default=50, ge=20, le=100)


class AdcChannel(Strict):
    channel: int = Field(ge=0, le=7)
    full_scale_v: float = Field(gt=0, le=30)
    offset_v: float = Field(default=0, ge=-2, le=2)


class BatteryParams(Strict):
    warn_v: float = Field(default=7.0, ge=5, le=9)
    critical_v: float = Field(default=6.8, ge=5, le=9)
    critical_seconds: float = Field(default=3, ge=.5, le=30)
    rearm_v: float = Field(default=7.2, ge=5, le=9)
    max_plausible_v: float = Field(default=9.0, ge=7, le=12)
    min_plausible_v: float = Field(default=4.0, ge=1, le=7)
    filter_seconds: float = Field(default=1.0, ge=.2, le=5)
    stale_seconds: float = Field(default=2.0, ge=.5, le=10)
    # 'adc': batería CTRL leída por el ADS7830. 'usb': Raspberry por USB-C (batería CTRL desconectada);
    # entonces CTRL se vigila con el bajo voltaje que reporta la propia Pi (vcgencmd get_throttled).
    ctrl_source: Literal['adc', 'usb'] = 'adc'
    ctrl: AdcChannel | None = None
    load: AdcChannel | None = None
    adc_verified: bool = False

    @model_validator(mode='after')
    def ordered(self):
        if not (self.critical_v < self.warn_v and self.critical_v < self.rearm_v):
            raise ValueError('Umbrales: crítico < aviso y crítico < rearme')
        if self.ctrl and self.load and self.ctrl.channel == self.load.channel:
            raise ValueError('CTRL y LOAD no pueden compartir canal ADC')
        if self.adc_verified and not (self.load and (self.ctrl or self.ctrl_source == 'usb')):
            raise ValueError('Configura LOAD (y CTRL si la Raspberry usa la batería CTRL) antes de verificarlos')
        return self


class ObstacleParams(Strict):
    stop_cm: float = Field(default=35, ge=20, le=150)
    max_lateral_steps: int = Field(default=2, ge=0, le=2)
    head_settle_s: float = Field(default=.4, ge=.1, le=2)
    reading_max_age_s: float = Field(default=.5, ge=.1, le=2)
    min_samples: int = Field(default=3, ge=1, le=9)
    ultrasonic_levels_verified: bool = False


class FollowParams(Strict):
    stop_distance_m: float = Field(default=1.0, ge=1.0, le=3)
    person_height_mm: float = Field(default=1700, ge=1000, le=2100)
    # Ancho supuesto pequeño a propósito: si la persona sale recortada, sobreestima la cercanía.
    person_width_mm: float = Field(default=400, ge=250, le=700)
    focal_px: float = Field(default=634, ge=200, le=2000)
    distance_calibrated: bool = False
    min_fps: float = Field(default=4, ge=4, le=30)
    max_detection_age_s: float = Field(default=.7, gt=0, le=.7)
    lost_seconds: float = Field(default=1.0, ge=.3, le=5)
    body_turn: bool = False
    body_turn_threshold_deg: float = Field(default=20, ge=5, le=45)
    head_dead_zone: float = Field(default=.06, ge=0, le=.3)
    camera_hfov_deg: float = Field(default=53.5, ge=20, le=180)   # OV5647, verificar
    camera_vfov_deg: float = Field(default=41.4, ge=15, le=180)
    ultrasonic_align_deg: float = Field(default=6, ge=1, le=20)
    doubtful_iou: float = Field(default=.3, ge=.05, le=.9)


class GestureParams(Strict):
    min_confidence: float = Field(default=.8, ge=.5, le=1)
    palm_hold_s: float = Field(default=.3, ge=.3, le=2)
    other_hold_s: float = Field(default=.6, ge=.6, le=3)
    min_frames: int = Field(default=2, ge=2, le=10)
    rearm_s: float = Field(default=1.5, ge=1.5, le=10)


class SafetyParams(Strict):
    tilt_limit_deg: float = Field(default=20, ge=5, le=20)
    manual_timeout_s: float = Field(default=.5, gt=0, le=.5)
    lease_s: float = Field(default=2, ge=1, le=5)
    imu_calibrated: bool = False


class MotionConfig(Strict):
    schema_version: Literal[1] = 1
    geometry: Geometry = Field(default_factory=Geometry)
    mounts: list[LegMount] = Field(default_factory=lambda: [LegMount() for _ in range(6)])
    joints: dict[str, JointCalibration] = Field(default_factory=dict)
    motion: MotionParams = Field(default_factory=MotionParams)
    battery: BatteryParams = Field(default_factory=BatteryParams)
    obstacle: ObstacleParams = Field(default_factory=ObstacleParams)
    follow: FollowParams = Field(default_factory=FollowParams)
    gestures: GestureParams = Field(default_factory=GestureParams)
    safety: SafetyParams = Field(default_factory=SafetyParams)

    @model_validator(mode='after')
    def complete(self):
        if len(self.mounts) != 6:
            raise ValueError('Se requieren seis montajes de tibia')
        unknown = set(self.joints) - set(ALL_JOINTS)
        if unknown:
            raise ValueError(f'Articulaciones desconocidas: {sorted(unknown)}')
        for name in ALL_JOINTS:
            if name not in self.joints:
                self.joints[name] = default_joint(name)
        return self

    def geo_limits(self, name: str) -> tuple[float, float]:
        joint = self.joints[name]
        return joint.geo_min_deg, joint.geo_max_deg


def default_joint(name: str) -> JointCalibration:
    kind = name.split('_')[-1]
    low, high = PROPOSED_LIMITS.get(kind, (CURRENT_SERVO_LIMITS[0], CURRENT_SERVO_LIMITS[1]))
    return JointCalibration(geo_min_deg=low, geo_max_deg=high)


def effective_limits(config: MotionConfig, name: str, physical: bool) -> tuple[float, float]:
    """Límites geométricos vigentes.

    Simulación: límites propuestos por articulación. Físico: los actuales del banco
    (ángulo de servo y pulso, convertidos con signo/trim) hasta que el usuario
    apruebe los nuevos para esa articulación; incluso aprobados, nunca se sale del
    rango de pulso del banco.
    """
    joint = config.joints[name]
    if not physical:
        return joint.geo_min_deg, joint.geo_max_deg
    if joint.sign is None:
        return (math.inf, -math.inf)  # vacío: rechaza cualquier ángulo

    def geo_from_servo(servo):
        return 90 + joint.sign * (servo - 90 - joint.trim_deg)

    def servo_from_pulse(pulse):
        return 90 + (pulse - joint.pulse_at_90_us) / joint.us_per_degree

    pulse_range = sorted(geo_from_servo(servo_from_pulse(p)) for p in (joint.pulse_min_us, joint.pulse_max_us))
    if joint.new_limits_approved:
        low, high = joint.geo_min_deg, joint.geo_max_deg
    else:
        low, high = sorted(geo_from_servo(s) for s in (joint.servo_min_deg, joint.servo_max_deg))
    return max(low, pulse_range[0]), min(high, pulse_range[1])


def physical_blockers(config: MotionConfig) -> list[str]:
    """Motivos que impiden el modo físico de patas. Lista vacía = desbloqueable."""
    reasons = []
    pending = [str(i) for i, m in enumerate(config.mounts, 1) if not m.confirmed]
    if pending:
        reasons.append('Montaje de tibia sin confirmar en patas ' + ', '.join(pending))
    for i, m in enumerate(config.mounts, 1):
        if m.confirmed and m.phi_tibia > PHI_TIBIA_MAX_CONFIRMABLE:
            reasons.append(f'Pata {i}: PHI_TIBIA {m.phi_tibia}° no permite caminar')
    unsigned = [n for n in ALL_JOINTS if config.joints[n].sign is None or not config.joints[n].confirmed]
    if unsigned:
        reasons.append(f'{len(unsigned)} articulaciones sin signo/trim confirmados')
    b = config.battery
    if not (b.load and b.adc_verified and (b.ctrl or b.ctrl_source == 'usb')):
        reasons.append('ADC LOAD sin verificar con multímetro' if b.ctrl_source == 'usb'
                       else 'ADC CTRL/LOAD sin verificar con multímetro')
    return reasons


class ConfigStore:
    """Carga/guarda atómicamente. Un archivo corrupto nunca desbloquea nada."""

    def __init__(self, path: Path, mapping_path: Path | None = None):
        self.path = Path(path)
        self.mapping_path = Path(mapping_path) if mapping_path else None
        self.error: str | None = None
        self.config = MotionConfig()
        if self.path.exists():
            try:
                self.config = MotionConfig.model_validate(json.loads(self.path.read_text()))
            except (ValueError, OSError, TypeError) as exc:
                self.error = f'Configuración inválida, se usan valores seguros: {exc}'
                self.config = MotionConfig()
        else:
            self._seed_from_mapping()

    def _seed_from_mapping(self):
        """Toma pulso de referencia, µs/° y límites del Servo Test Center; nunca el signo."""
        if not self.mapping_path or not self.mapping_path.exists():
            return
        try:
            servos = json.loads(self.mapping_path.read_text())['servos']
        except (ValueError, OSError, KeyError, TypeError):
            return
        for name in ALL_JOINTS:
            record = servos.get(name) or {}
            try:
                if record.get('reference_angle') == 90 and record.get('reference_us'):
                    self.config.joints[name].pulse_at_90_us = float(record['reference_us'])
                if record.get('us_per_degree'):
                    self.config.joints[name].us_per_degree = float(record['us_per_degree'])
                if record.get('minimum') is not None and record.get('maximum') is not None:
                    self.config.joints[name].servo_min_deg = float(record['minimum'])
                    self.config.joints[name].servo_max_deg = float(record['maximum'])
                for key, target in (('pulse_min', 'pulse_min_us'), ('pulse_max', 'pulse_max_us')):
                    if record.get(key):
                        setattr(self.config.joints[name], target, float(record[key]))
            except ValueError:
                self.config.joints[name] = default_joint(name)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        with temporary.open('w') as stream:
            json.dump(self.config.model_dump(mode='json'), stream, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.path)
        self.error = None

    def apply(self, mutate):
        """Aplica un cambio sobre una copia validada; si falla, nada cambia."""
        candidate = MotionConfig.model_validate(self.config.model_dump())
        mutate(candidate)
        candidate = MotionConfig.model_validate(candidate.model_dump())
        previous, self.config = self.config, candidate
        try:
            self.save()
        except OSError:
            self.config = previous
            raise
        return self.config


def finite(*values: float) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)
