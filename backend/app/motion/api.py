"""API REST del movimiento. El servidor valida todo; los límites del navegador no cuentan.

STOP y EMERGENCIA no requieren el lease: cualquier cliente puede detener.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .config import (ALL_JOINTS, PHI_TIBIA_MAX_CONFIRMABLE, PHI_TIBIA_PRESETS, AdcChannel, ConfigStore,
                     physical_blockers)
from .controller import ACTIONS, MotionController
from .heartbeat import Heartbeat
from .output import PhysicalOutput
from .planner import DIRECTIONS
from .sensors import SimSensorState

ROOT = Path(__file__).resolve().parents[3]
# Las pruebas automáticas redirigen la configuración a un directorio temporal.
CONFIG_DIR = Path(os.environ.get('HEXAVISION_MOTION_CONFIG_DIR', ROOT / 'config'))
store = ConfigStore(CONFIG_DIR / 'local.motion.json', ROOT / 'config/local.servo-mapping.json')


def physical_factory():
    """Sesión I²C exclusiva (el mismo flock del Servo Test Center) y escritor multicanal."""
    from ..commissioning import pca
    return PhysicalOutput(lambda: pca.HardwareSession(ROOT / 'config/local.servo-i2c.lock'), pca.MultiServoDriver)


def physical_sensors(bus, config):
    from ..robotics.drivers import MPU6050, Ultrasonic
    from .sensors import PhysicalSensors
    imu = None
    try:
        imu = MPU6050(bus)
        imu.configure()  # solo registros del IMU (0x68), nunca PWM
    except (OSError, RuntimeError):
        imu = None
    ultrasonic = None
    if config.obstacle.ultrasonic_levels_verified:
        try:
            ultrasonic = Ultrasonic.open(levels_verified=True)
        except Exception:
            ultrasonic = None
    return PhysicalSensors(bus, config, imu, ultrasonic)


robot = MotionController(store, physical_factory=physical_factory)
robot.sensor_factory = physical_sensors
robot.heartbeat = Heartbeat(CONFIG_DIR / 'local.motion-heartbeat.json')
from ..leds.link import LedLink  # noqa: E402
robot.led_link = LedLink()
router = APIRouter(tags=['Movimiento'])


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Claim(Strict):
    token: str | None = None


class Step(Strict):
    direction: Literal[tuple(DIRECTIONS)]
    hold: bool = False


class Action(Strict):
    name: Literal[ACTIONS]
    params: dict[str, float | int] = Field(default_factory=dict, max_length=6)


class Settings(Strict):
    speed_factor: float | None = Field(default=None, ge=.1, le=1)
    step_mm: float | None = Field(default=None, ge=5, le=30)
    lift_mm: float | None = Field(default=None, ge=10, le=40)
    turn_per_cycle_deg: float | None = Field(default=None, ge=1, le=10)
    body_turn: bool | None = None


def guarded(fn, *args):
    try:
        with robot.lock:
            fn(*args)
            return robot.snapshot()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post('/api/control/claim')
def claim(req: Claim):
    with robot.lock:
        try:
            return {'token': robot.claim(req.token), 'lease_seconds': robot.config.safety.lease_s,
                    'mode': robot.mode_name}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc


@router.get('/api/motion/state')
def state():
    return robot.snapshot()


@router.post('/api/motion/arm')
@router.post('/api/robot/arm')
def arm(x_control_token: str | None = Header(default=None)):
    return guarded(robot.arm, x_control_token)


@router.post('/api/motion/disarm')
@router.post('/api/robot/disarm')
def disarm():
    return guarded(robot.disarm, 'Desarmado desde la web')


@router.post('/api/motion/stop')
@router.post('/api/robot/halt')
def stop():
    from ..commissioning.api import manager
    manager.stop(reason='STOP global')
    return guarded(robot.stop, 'STOP desde la web')


@router.post('/api/motion/emergency')
@router.post('/api/robot/stop')
def emergency():
    from ..commissioning.api import manager
    try:
        manager.stop(emergency=True, reason='EMERGENCIA global')
    finally:
        with robot.lock:
            robot.emergency_stop('EMERGENCIA desde la web')
    return robot.snapshot()


@router.post('/api/motion/reset')
@router.post('/api/robot/reset-stop')
def reset(x_control_token: str | None = Header(default=None)):
    return guarded(robot.reset, x_control_token)


@router.post('/api/motion/step')
def step(req: Step, x_control_token: str | None = Header(default=None)):
    try:
        robot.manual_step(req.direction, x_control_token, req.hold)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.post('/api/motion/release')
def release(x_control_token: str | None = Header(default=None)):
    return guarded(robot.manual_release, x_control_token)


@router.post('/api/motion/action')
def action(req: Action, x_control_token: str | None = Header(default=None)):
    try:
        robot.request_action(req.name, req.params, x_control_token)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.post('/api/motion/settings')
def settings(req: Settings, x_control_token: str | None = Header(default=None)):
    def apply():
        robot.check_owner(x_control_token)
        if robot.moving:
            raise ValueError('Detén el movimiento antes de cambiar parámetros')
        changes = req.model_dump(exclude_none=True)
        body_turn = changes.pop('body_turn', None)

        def mutate(config):
            for key, value in changes.items():
                setattr(config.motion, key, value)
            if body_turn is not None:
                config.follow.body_turn = body_turn
        robot.store.apply(mutate)
        robot.rebuild()
    return guarded(apply)


@router.post('/api/motion/sim/sensors')
def sim_sensors(req: SimSensorState, x_control_token: str | None = Header(default=None)):
    def apply():
        robot.check_owner(x_control_token)
        if robot.physical:
            raise ValueError('Los sensores simulados solo existen en modo SIMULACIÓN')
        robot.sim_sensors.configure(req)
    return guarded(apply)


# --- Calibración y preparación física (fase 4) --------------------------------
class JointPatch(Strict):
    sign: Literal[1, -1, 0] | None = None          # 0 = sin calibrar
    trim_deg: float | None = Field(default=None, ge=-15, le=15)
    us_per_degree: float | None = Field(default=None, ge=5, le=15)
    pulse_at_90_us: float | None = Field(default=None, ge=1000, le=2000)
    geo_min_deg: float | None = Field(default=None, ge=0, le=180)
    geo_max_deg: float | None = Field(default=None, ge=0, le=180)
    approve_new_limits: bool | None = None
    confirmed: bool | None = None


class MountPatch(Strict):
    mount: Literal['original', 'actual', 'recomendado', 'medido']
    phi_tibia: float | None = Field(default=None, ge=60, le=180)
    confirmed: bool = False


class BatteryPatch(Strict):
    ctrl_source: Literal['adc', 'usb'] | None = None
    ctrl: AdcChannel | None = None
    load: AdcChannel | None = None
    adc_verified: bool = False
    warn_v: float | None = Field(default=None, ge=5, le=9)
    critical_v: float | None = Field(default=None, ge=5, le=9)
    rearm_v: float | None = Field(default=None, ge=5, le=9)


class MiscPatch(Strict):
    floor_hip_height_mm: float | None = Field(default=None, ge=10, le=100)
    ultrasonic_levels_verified: bool | None = None
    imu_calibrated: bool | None = None


class ModeRequest(Strict):
    mode: Literal['SIMULACION', 'FISICO']
    secured: bool = False


class Activate(Strict):
    group: Literal['leg1', 'leg2', 'leg3', 'leg4', 'leg5', 'leg6', 'head']
    supported: bool = False


def editable(token):
    robot.check_owner(token)
    if robot.physical or robot.armed or robot.moving:
        raise ValueError('La calibración se edita en SIMULACIÓN, desarmado y quieto')


def config_view():
    config = robot.config
    return dict(config=config.model_dump(mode='json'), blockers=physical_blockers(config),
                presets=PHI_TIBIA_PRESETS, phi_max_confirmable=PHI_TIBIA_MAX_CONFIRMABLE,
                error=robot.store.error, mode=robot.mode_name)


def change(token, mutate):
    try:
        with robot.lock:
            editable(token)
            robot.store.apply(mutate)
            robot.rebuild()
            robot.feet = robot._initial_feet() if robot.posture == 'PISO' else robot.feet
            robot.angles = robot.kin.inverse(robot.feet)
            return config_view()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get('/api/motion/config')
def get_config():
    with robot.lock:
        return config_view()


@router.post('/api/motion/config/joint/{name}')
def patch_joint(name: str, req: JointPatch, x_control_token: str | None = Header(default=None)):
    if name not in ALL_JOINTS:
        raise HTTPException(404, 'Articulación desconocida')
    changes = req.model_dump(exclude_none=True)

    def mutate(config):
        joint = config.joints[name]
        calibration_fields = {'sign', 'trim_deg', 'us_per_degree', 'pulse_at_90_us'}
        if calibration_fields & set(changes):
            joint.confirmed = False   # cualquier cambio exige volver a confirmar
        if 'sign' in changes:
            joint.sign = changes['sign'] or None
        for key in ('trim_deg', 'us_per_degree', 'pulse_at_90_us'):
            if key in changes:
                setattr(joint, key, changes[key])
        if {'geo_min_deg', 'geo_max_deg'} & set(changes):
            low, high = changes.get('geo_min_deg', joint.geo_min_deg), changes.get('geo_max_deg', joint.geo_max_deg)
            if low >= high:
                raise ValueError('Mínimo debe ser menor que máximo')
            joint.geo_min_deg, joint.geo_max_deg = low, high
            joint.new_limits_approved = False
        if 'approve_new_limits' in changes:
            joint.new_limits_approved = changes['approve_new_limits']
        if changes.get('confirmed') is not None:
            if changes['confirmed'] and joint.sign is None:
                raise ValueError('Define el signo antes de confirmar')
            joint.confirmed = changes['confirmed']
    return change(x_control_token, mutate)


@router.post('/api/motion/config/mount/{leg}')
def patch_mount(leg: int, req: MountPatch, x_control_token: str | None = Header(default=None)):
    if not 1 <= leg <= 6:
        raise HTTPException(404, 'Pata desconocida')
    phi = req.phi_tibia if req.mount == 'medido' else PHI_TIBIA_PRESETS[req.mount]
    if phi is None:
        raise HTTPException(422, 'Indica el PHI_TIBIA medido')

    def mutate(config):
        if req.confirmed and phi > PHI_TIBIA_MAX_CONFIRMABLE:
            raise ValueError(f'Con PHI_TIBIA {phi}° la tibia queda casi en 0° al caminar: monta el brazo 3 dientes hacia el piso')
        mount = config.mounts[leg - 1]
        mount.mount, mount.phi_tibia, mount.confirmed = req.mount, phi, req.confirmed
    return change(x_control_token, mutate)


@router.post('/api/motion/config/battery')
def patch_battery(req: BatteryPatch, x_control_token: str | None = Header(default=None)):
    def mutate(config):
        b = config.battery
        if req.ctrl_source is not None:
            b.ctrl_source = req.ctrl_source
        b.ctrl, b.load = req.ctrl or b.ctrl, req.load or b.load
        for key in ('warn_v', 'critical_v', 'rearm_v'):
            value = getattr(req, key)
            if value is not None:
                setattr(b, key, value)
        b.adc_verified = req.adc_verified
        config.battery = type(b).model_validate(b.model_dump())
    return change(x_control_token, mutate)


@router.post('/api/motion/config/misc')
def patch_misc(req: MiscPatch, x_control_token: str | None = Header(default=None)):
    def mutate(config):
        if req.floor_hip_height_mm is not None:
            config.motion.floor_hip_height_mm = req.floor_hip_height_mm
        if req.ultrasonic_levels_verified is not None:
            config.obstacle.ultrasonic_levels_verified = req.ultrasonic_levels_verified
        if req.imu_calibrated is not None:
            config.safety.imu_calibrated = req.imu_calibrated
    return change(x_control_token, mutate)


@router.post('/api/motion/mode')
def set_mode(req: ModeRequest, request: Request, x_servo_key: str | None = Header(default=None),
             x_control_token: str | None = Header(default=None)):
    if req.mode == 'FISICO':
        from ..commissioning.api import authorize
        authorize(request, x_servo_key, x_control_token)  # misma clave local y origen que el banco
    try:
        with robot.lock:
            robot.set_physical(req.mode == 'FISICO', x_control_token, req.secured)
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.post('/api/motion/activate')
def activate(req: Activate, request: Request, x_servo_key: str | None = Header(default=None),
             x_control_token: str | None = Header(default=None)):
    from ..commissioning.api import authorize
    authorize(request, x_servo_key, x_control_token)
    try:
        with robot.lock:
            robot.activate_group(req.group, x_control_token, req.supported)
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


# --- Seguimiento (fase 5) --------------------------------------------------------
class FollowRequest(Strict):
    action: Literal['start', 'stop', 'resume']


class FollowCalibration(Strict):
    distance_m: float = Field(ge=1, le=6)


def current_vision():
    return robot.vision_source() if robot.vision_source else None


@router.post('/api/motion/follow')
def follow(req: FollowRequest, x_control_token: str | None = Header(default=None)):
    vision = current_vision()
    try:
        with robot.lock:
            if req.action == 'start':
                robot.follow_start(x_control_token, vision)
            elif req.action == 'resume':
                robot.follow_resume(x_control_token, vision)
            else:
                robot.follow_stop(x_control_token)
            return robot.snapshot()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post('/api/motion/follow/calibrate')
def follow_calibrate(req: FollowCalibration, x_control_token: str | None = Header(default=None)):
    vision = current_vision()
    try:
        with robot.lock:
            robot.follow_calibrate(x_control_token, vision, req.distance_m)
            return robot.snapshot()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
