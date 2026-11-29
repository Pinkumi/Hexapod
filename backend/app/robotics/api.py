"""API de simulación/commissioning. No existe ruta que abra salidas físicas."""
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .controller import RobotController

robot = RobotController()
router = APIRouter()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Claim(StrictModel):
    token: str | None = None


class Command(StrictModel):
    direction: Literal['forward', 'back', 'left', 'right', 'turn_left', 'turn_right', 'stop']
    speed: float = Field(default=0, ge=0, le=.3)


class Mode(StrictModel):
    mode: Literal['IDLE', 'MANUAL', 'AUTONOMOUS', 'GESTURE_CONTROL', 'CALIBRATION']


class CalibrationPatch(StrictModel):
    neutral: float | None = Field(default=None, ge=0, le=180)
    minimum: float | None = Field(default=None, ge=0, le=180)
    maximum: float | None = Field(default=None, ge=0, le=180)
    inverted: bool | None = None
    offset: float | None = Field(default=None, ge=-90, le=90)
    max_velocity: float | None = Field(default=None, gt=0, le=60)
    max_acceleration: float | None = Field(default=None, gt=0, le=180)
    identified: bool | None = None
    calibrated: bool | None = None
    pulse_min: float | None = Field(default=None, ge=500, le=2500)
    pulse_max: float | None = Field(default=None, ge=500, le=2500)


class Step(StrictModel):
    delta: float = Field(ge=-2, le=2)


class Head(StrictModel):
    pan: float = Field(ge=0, le=180)
    tilt: float = Field(ge=0, le=180)


class Settings(StrictModel):
    gait: Literal['wave', 'ripple', 'tripod'] = 'wave'
    height: float = Field(default=25, ge=10, le=60)
    step: float = Field(default=10, ge=0, le=30)
    lift: float = Field(default=5, ge=0, le=15)
    frequency: float = Field(default=.15, ge=.05, le=.5)


class Fixture(StrictModel):
    enabled: bool = False
    distance_cm: float | None = Field(default=None, ge=2, le=299)
    pan: float = Field(default=0, ge=-90, le=90)
    roll: float = Field(default=0, ge=-90, le=90)
    pitch: float = Field(default=0, ge=-90, le=90)
    battery_fault: bool = False


class LEDRequest(StrictModel):
    rgb: list[int] = Field(min_length=3, max_length=3)
    brightness: float = Field(default=.05, ge=0, le=.2)


def call(fn, *args):
    with robot.lock:
        try:
            fn(*args)
            return robot.snapshot()
        except (ValueError, KeyError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc


@router.post('/api/control/claim')
def claim(req: Claim):
    with robot.lock:
        try:
            return {'token': robot.claim(req.token), 'lease_seconds': 2, 'scope': 'SIMULATED'}
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc


@router.post('/api/robot/arm')
def arm(x_control_token: str | None = Header(default=None)):
    return call(robot.arm, x_control_token)


@router.post('/api/robot/disarm')
def disarm():
    from ..commissioning.api import manager
    manager.stop(reason='Desarmado global: conservar señal del servo individual')
    return call(robot.halt, 'Desarmado', False, True)


@router.post('/api/robot/stop')
def emergency():
    from ..commissioning.api import manager
    manager.stop(emergency=True)
    return call(robot.halt, 'EMERGENCY_STOP', True)


@router.post('/api/robot/halt')
def halt():
    from ..commissioning.api import manager
    manager.stop()
    return call(robot.halt, 'STOP operador')


@router.post('/api/robot/reset-stop')
def reset(x_control_token: str | None = Header(default=None)):
    return call(robot.reset, x_control_token)


@router.post('/api/robot/mode')
def mode(req: Mode, x_control_token: str | None = Header(default=None)):
    return call(robot.set_mode, req.mode, x_control_token)


@router.post('/api/robot/command')
def command(req: Command, x_control_token: str | None = Header(default=None)):
    return call(robot.send, req.direction, req.speed, x_control_token)


@router.get('/api/calibration')
def calibration():
    with robot.lock:
        return robot.calibration.state()


@router.post('/api/calibration/{name}')
def calibration_save(name: str, req: CalibrationPatch, x_control_token: str | None = Header(default=None)):
    return call(robot.calibrate, name, req.model_dump(exclude_none=True), x_control_token)


@router.post('/api/calibration/{name}/step')
def step(name: str, req: Step, x_control_token: str | None = Header(default=None)):
    return call(robot.step_servo, name, req.delta, x_control_token)


@router.post('/api/calibration/{name}/disable')
def disable(name: str, x_control_token: str | None = Header(default=None)):
    with robot.lock:
        try:
            robot.check_owner(x_control_token)
            if robot.mode != 'CALIBRATION':
                raise ValueError('Requiere CALIBRATION')
            robot.servos.disable(name)
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.post('/api/head')
def head(req: Head, x_control_token: str | None = Header(default=None)):
    with robot.lock:
        try:
            robot.check_owner(x_control_token)
            if not robot.armed or robot.mode not in ('IDLE', 'MANUAL') or robot.amplitude > .001:
                raise ValueError('Cabeza manual requiere reposo o MANUAL detenido')
            robot.head_mode = "MANUAL"
            robot.head.move(req.pan, req.tilt, robot.clock())
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.post('/api/motion/settings')
def settings(req: Settings, x_control_token: str | None = Header(default=None)):
    with robot.lock:
        try:
            robot.check_owner(x_control_token)
            if robot.amplitude > .001 or robot.walk_angles or robot.servos.pending:
                raise ValueError('Detén antes de cambiar parámetros')
            robot.settings = req.model_dump()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.post('/api/simulation/sensors')
def fixture(req: Fixture, x_control_token: str | None = Header(default=None)):
    return call(robot.set_fixture, req.model_dump(exclude={'enabled'}) if req.enabled else None, x_control_token)


@router.post('/api/leds')
def leds(req: LEDRequest, x_control_token: str | None = Header(default=None)):
    with robot.lock:
        try:
            robot.check_owner(x_control_token)
            if robot.emergency or robot.fault:
                raise ValueError('Parada/fallo activo')
            return robot.leds.set(req.rgb, req.brightness)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc


@router.get('/api/hardware/status')
def hardware():
    from ..commissioning.api import manager
    tests = manager.status()
    return {'physical_outputs_locked': not tests['output_may_hold'],
            'walking_outputs_locked': True, 'individual_test_state': tests['state'],
            'i2c_nodes': [str(p) for p in Path('/dev').glob('i2c-*')],
            'detected_devices': (tests['diagnostics'] or {}).get('devices'),
            'reason': 'Pruebas individuales exclusivamente mediante Servo Test Center',
            'reference_addresses': ['0x40', '0x41', '0x48', '0x68']}


@router.post('/api/hardware/enable')
def enable():
    raise HTTPException(423, 'Marcha física bloqueada: usa Servo Test Center para pruebas individuales autorizadas')


class Posture(StrictModel):
    height: float = Field(default=25, ge=10, le=60)
    roll: float = Field(default=0, ge=-5, le=5)
    pitch: float = Field(default=0, ge=-5, le=5)
    yaw: float = Field(default=0, ge=-5, le=5)


@router.post('/api/motion/posture')
def posture(req: Posture, x_control_token: str | None = Header(default=None)):
    with robot.lock:
        try:
            robot.check_owner(x_control_token)
            if not robot.armed or robot.mode != 'IDLE' or robot.walk_angles or robot.amplitude > .001:
                raise ValueError('Requiere IDLE armado y transición terminada')
            if not robot.calibration.legs_ready():
                raise ValueError('Calibra las 18 articulaciones')
            feet = robot.kinematics.neutral(req.height)
            targets = robot.kinematics.servo_angles(feet, robot.calibration, roll=req.roll, pitch=req.pitch, yaw=req.yaw)
            robot.servos.move(targets, robot.clock())
            robot.feet = feet
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()


@router.get('/api/greeting/preview')
def greeting(leg: int = 1):
    from .stability import greeting_preview
    with robot.lock:
        try:
            return greeting_preview(robot.kinematics, leg-1)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


class HeadMode(StrictModel):
    mode: Literal['MANUAL', 'TRACK', 'SCAN']


@router.post('/api/head/mode')
def head_mode(req: HeadMode, x_control_token: str | None = Header(default=None)):
    with robot.lock:
        try:
            robot.check_owner(x_control_token)
            if not robot.armed or robot.mode not in ('IDLE', 'MANUAL'):
                raise ValueError('Requiere armado y detenido')
            if robot.amplitude > .001 or robot.servos.pending:
                raise ValueError('Espera fin de movimiento')
            if req.mode != 'MANUAL' and not all(robot.calibration.servos[n].calibrated for n in ('head_pan','head_tilt')):
                raise ValueError('Calibra ambos ejes primero')
            robot.head_mode = req.mode
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return robot.snapshot()
