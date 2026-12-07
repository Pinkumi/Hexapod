"""API REST del movimiento. El servidor valida todo; los límites del navegador no cuentan.

STOP y EMERGENCIA no requieren el lease: cualquier cliente puede detener.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .config import ConfigStore
from .controller import ACTIONS, MotionController
from .planner import DIRECTIONS
from .sensors import SimSensorState

ROOT = Path(__file__).resolve().parents[3]
# Las pruebas automáticas redirigen la configuración a un directorio temporal.
CONFIG_DIR = Path(os.environ.get('HEXAVISION_MOTION_CONFIG_DIR', ROOT / 'config'))
store = ConfigStore(CONFIG_DIR / 'local.motion.json', ROOT / 'config/local.servo-mapping.json')
robot = MotionController(store)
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
