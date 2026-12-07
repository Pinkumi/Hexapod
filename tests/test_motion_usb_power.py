"""Raspberry alimentada por USB-C: CTRL se vigila con el bajo voltaje de la Pi; LOAD sigue obligatoria."""
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.motion.config import BatteryParams, ConfigStore, MotionConfig, physical_blockers
from app.motion.controller import MotionController, State
from app.motion.safety import BatteryGuard
from app.motion import sensors


def usb_params(**extra):
    return BatteryParams(ctrl_source='usb', load=dict(channel=4, full_scale_v=15), adc_verified=True, **extra)


def test_blockers_require_load_only_in_usb_mode():
    config = MotionConfig()
    config.battery = usb_params()
    assert not any('ADC' in r for r in physical_blockers(config))
    config.battery = BatteryParams(ctrl_source='usb')
    assert 'ADC LOAD sin verificar con multímetro' in physical_blockers(config)
    with pytest.raises(ValueError):
        BatteryParams(ctrl_source='adc', load=dict(channel=4, full_scale_v=15), adc_verified=True)  # falta CTRL


def test_guard_uses_pi_undervoltage_instead_of_ctrl_battery():
    guard = BatteryGuard(usb_params())
    ok = {'ctrl': (None, False), 'load': (7.9, True), 'ctrl_usb': dict(valid=True, undervoltage=False)}
    for t in range(10):
        guard.update(t * .1, ok)
    assert guard.can_start(1.0) == (True, None) and guard.status['ctrl'] == 'USB_OK'
    low = dict(ok, ctrl_usb=dict(valid=True, undervoltage=True))
    guard.update(1.1, low)
    assert not guard.can_start(1.1)[0] and not guard.latched     # aviso inmediato, sin bloqueo aún
    for t in range(12, 45):
        guard.update(t * .1, low)
    assert guard.latched == 'ctrl'
    with pytest.raises(ValueError, match='USB-C'):
        guard.try_rearm(4.5)
    for t in range(45, 60):
        guard.update(t * .1, ok)
    guard.try_rearm(6.0)
    assert guard.can_start(6.0)[0]
    stale = dict(ok, ctrl_usb=dict(valid=False))
    guard.update(9.0, stale)
    assert 'desconocido' in guard.can_start(9.0)[1]


def test_load_is_still_mandatory_in_usb_mode():
    guard = BatteryGuard(usb_params())
    reading = {'ctrl': (None, False), 'load': (None, False), 'ctrl_usb': dict(valid=True, undervoltage=False)}
    guard.update(0, reading)
    assert 'LOAD' in guard.can_start(0)[1]


def test_read_pi_power(monkeypatch):
    out = {'text': 'throttled=0x50005\n'}
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0, out['text'], ''))
    assert sensors.read_pi_power() == dict(valid=True, undervoltage=True, since_boot=True, throttled=0x50005)
    out['text'] = 'basura'
    assert not sensors.read_pi_power()['valid']


def test_controller_crouches_on_sustained_pi_undervoltage(tmp_path):
    class Clock:
        now = 100.0
        def __call__(self): return self.now
    clock = Clock()
    robot = MotionController(ConfigStore(tmp_path / 'm.json'), clock=clock)
    robot.config.battery = usb_params()
    robot.rebuild()
    robot.sim_sensors.configure(robot.sim_sensors.state.model_copy(update={'ctrl_v': None, 'ctrl_valid': False}))
    token = robot.claim()
    for _ in range(60):
        clock.now += .02; robot.tick(clock.now)
    robot.arm(token)
    robot.posture, robot.feet = 'DE_PIE', robot.planner.neutral(0)
    robot.angles = robot.kin.inverse(robot.feet)
    robot.manual_step('atras', token)          # CTRL ausente no impide moverse en modo USB-C
    robot.sim_sensors.configure(robot.sim_sensors.state.model_copy(update={'usb_undervoltage': True}))
    for _ in range(200):
        clock.now += .02; robot.tick(clock.now)
    assert robot.state == State.BLOQUEADO and robot.battery.latched == 'ctrl' and 'USB-C' in robot.notice


def test_api_saves_usb_source(tmp_path, monkeypatch):
    from app.main import app
    from app.motion import api
    robot = MotionController(ConfigStore(tmp_path / 'm.json'))
    monkeypatch.setattr(api, 'robot', robot)
    h = {'X-Control-Token': robot.claim()}
    body = {'ctrl_source': 'usb', 'load': {'channel': 4, 'full_scale_v': 15.2}, 'adc_verified': True}
    view = TestClient(app).post('/api/motion/config/battery', headers=h, json=body).json()
    assert view['config']['battery']['ctrl_source'] == 'usb' and not any('ADC' in b for b in view['blockers'])
