"""Fase 4: calibración y preparación física SOLO con buses falsos. Nunca abre I²C real."""
import json

import pytest
from fastapi.testclient import TestClient

from app.commissioning.pca import MultiServoDriver
from app.motion.config import ALL_JOINTS, ConfigStore, physical_blockers
from app.motion.controller import MotionController, State
from app.motion.heartbeat import Heartbeat
from app.motion.output import PhysicalOutput
from app.motion.sensors import PhysicalSensors
from app.robotics.drivers import MemoryBus


class Bus(MemoryBus):
    """ADS7830 falso: lectura 100/255 del fondo de escala en todas las entradas."""
    def write_byte(self, address, value):
        self.adc_command = value

    def read_byte(self, address):
        return 100

    def write_i2c_block_data(self, address, register, values):
        self.blocks = getattr(self, 'blocks', 0) + 1
        super().write_i2c_block_data(address, register, values)


class Session:
    def __init__(self, bus):
        self.bus, self.closed = bus, False

    def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.now = 50.0

    def __call__(self):
        return self.now


def complete_calibration(config):
    for mount in config.mounts:
        mount.confirmed = True
    for name in ALL_JOINTS:
        config.joints[name].sign = -1 if name.endswith('femur') else 1
        config.joints[name].confirmed = True
    config.battery = config.battery.model_validate(dict(
        ctrl=dict(channel=0, full_scale_v=20), load=dict(channel=4, full_scale_v=20), adc_verified=True))


@pytest.fixture
def rig(tmp_path):
    bus, sessions, clock = Bus(), [], Clock()

    def factory():
        session = Session(bus)
        sessions.append(session)
        return PhysicalOutput(lambda: session, MultiServoDriver)
    robot = MotionController(ConfigStore(tmp_path / 'motion.json'), clock=clock, physical_factory=factory)
    robot.sensor_factory = lambda b, c: PhysicalSensors(b, c)
    return robot, bus, clock, sessions


def run(robot, clock, seconds, dt=.02):
    end = clock.now + seconds
    while clock.now < end:
        clock.now += dt
        robot.tick(clock.now)


def pwm_writes(bus):
    return [w for w in bus.writes if w[1] >= 6 and w[1] < 0x46 and (w[1] - 6) % 4 in (2, 3)]


def test_multi_driver_requires_quiet_chips_and_activation():
    bus = Bus()
    driver = MultiServoDriver(bus)
    assert not bus.writes
    with pytest.raises(ValueError):
        driver.write({15: 1500})
    bus.registers[0x41, 6 + 4 * 3 + 2] = 5  # canal 3 de 0x41 con un pulso desconocido
    with pytest.raises(ValueError, match='desconocido'):
        driver.activate({15: 1500})
    assert not bus.writes
    bus.registers.clear()
    driver.activate({15: 1500, 14: 1550})
    assert bus.registers[0x41, 0xFE] == 121 and driver.active == {14, 15}
    assert (0x40, 0xFE, 121) not in bus.writes  # el otro chip no se toca
    count = len(bus.writes)
    driver.write({15: 1500})  # sin cambio: no se reescribe
    assert len(bus.writes) == count
    with pytest.raises(ValueError):
        driver.write({16: 1500})
    driver.disable_all()
    assert (0x40, 0xFD, 0x10) in bus.writes and (0x41, 0xFD, 0x10) in bus.writes and not driver.active


def test_physical_output_uses_sign_trim_and_pulse_limits():
    store_config = ConfigStore.__new__(ConfigStore)
    from app.motion.config import MotionConfig
    config = MotionConfig()
    complete_calibration(config)
    config.joints['leg1_femur'].trim_deg = 2
    out = PhysicalOutput(lambda: Session(Bus()), MultiServoDriver)
    with pytest.raises(ValueError):
        out.write({'leg1_femur': 100}, config)
    out.activate(['leg1_femur'], {'leg1_femur': 100}, config)
    assert out.pulses['leg1_femur'] == pytest.approx(1500 + (-10 + 2) * 10)  # signo −1, trim +2°
    with pytest.raises(ValueError, match='pulso'):
        out.write({'leg1_femur': 20}, config)
    config.joints['leg1_coxa'].confirmed = False
    with pytest.raises(ValueError, match='sin confirmar'):
        out.activate(['leg1_coxa'], {'leg1_coxa': 90}, config)


def test_physical_mode_locked_until_calibration_complete(rig):
    robot, bus, clock, sessions = rig
    token = robot.claim()
    with pytest.raises(ValueError, match='bloqueado'):
        robot.set_physical(True, token)
    assert not sessions and not bus.writes
    complete_calibration(robot.config)
    robot.config.mounts[1].confirmed = False
    assert physical_blockers(robot.config)
    with pytest.raises(ValueError):
        robot.set_physical(True, token)


def test_staged_activation_then_walk_on_fake_bus(rig):
    robot, bus, clock, sessions = rig
    complete_calibration(robot.config)
    robot.rebuild()
    token = robot.claim()
    robot.set_physical(True, token)
    assert robot.mode_name == 'FISICO' and robot.posture == 'INTERMEDIA'
    assert all(abs(robot.config.joints[n].servo_angle(a) - 90) < 1e-9 for n, a in robot.angles.items())
    assert not pwm_writes(bus), 'cambiar de modo no envía pulsos'
    run(robot, clock, .5)
    token = robot.claim(token)
    with pytest.raises(ValueError, match='activa'):
        robot.arm(token)
    with pytest.raises(ValueError, match='soporte'):
        robot.activate_group('leg1', token, False)
    robot.activate_group('leg1', token, True)
    assert len(robot.output.enabled) == 3 and pwm_writes(bus)
    with pytest.raises(ValueError, match='activo'):
        robot.activate_group('leg1', token, True)
    for group in ('leg2', 'leg3', 'leg4', 'leg5', 'leg6'):
        robot.activate_group(group, token, True)
    with pytest.raises(ValueError):
        robot.arm(token)  # falta la cabeza
    robot.activate_group('head', token, True)
    robot.arm(token)
    assert robot.state == State.INACTIVO
    before = bus.blocks
    for name in ('agacharse', 'levantarse'):   # sobre el soporte: postura de piso; luego, en el piso, de pie
        robot.request_action(name, {}, token)
        for _ in range(120):
            token = robot.claim(token)
            run(robot, clock, 1)
            if not robot.moving:
                break
    assert robot.posture == 'DE_PIE' and bus.blocks > before + 100
    with pytest.raises(ValueError):
        robot.set_physical(False, token)  # armado
    robot.emergency_stop('prueba')
    assert (0x40, 0xFD, 0x10) in bus.writes and (0x41, 0xFD, 0x10) in bus.writes
    assert not robot.output.enabled and robot.posture == 'DESCONOCIDA'
    robot.reset(robot.claim(token))
    assert robot.posture == 'INTERMEDIA'  # se reactivará comandando 90° de servo
    with pytest.raises(ValueError, match='Confirma'):
        robot.activate_group('leg1', robot.claim(token), True) or robot.set_physical(False, robot.claim(token))
    robot.set_physical(False, robot.claim(token), secured=True)
    assert robot.mode_name == 'SIMULACION' and sessions[-1].closed


def test_physical_battery_needs_verified_adc(rig):
    robot, bus, clock, sessions = rig
    complete_calibration(robot.config)
    robot.config.battery.adc_verified = True
    token = robot.claim()
    robot.set_physical(True, token)
    run(robot, clock, .5)
    battery = robot.battery.snapshot(clock.now)
    assert battery['ctrl']['filtered'] == pytest.approx(100 / 255 * 20)
    robot.config.battery.adc_verified = False
    run(robot, clock, 3)
    with pytest.raises(ValueError, match='batería|Batería'):
        robot.activate_group('leg1', robot.claim(token), True)


def test_heartbeat_and_external_watchdog(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('motion_watchdog', 'scripts/motion_watchdog.py')
    watchdog = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(watchdog)
    path = tmp_path / 'beat.json'
    wall = [1000.0]
    beat = Heartbeat(path, wall=lambda: wall[0])
    beat.beat(0, True)
    assert json.loads(path.read_text())['physical_active']
    bus = Bus()
    factory = lambda: Session(bus)
    assert watchdog.check(path, 1.0, factory, now=lambda: 1000.5, is_alive=lambda p: False) == 'OK'
    assert watchdog.check(path, 1.0, factory, now=lambda: 1003, is_alive=lambda p: True, log=lambda m: None) == 'BLOQUEADO_VIVO'
    assert not bus.writes
    assert watchdog.check(path, 1.0, factory, now=lambda: 1003, is_alive=lambda p: False, log=lambda m: None) == 'CORTADO'
    assert (0x40, 0xFD, 0x10) in bus.writes and (0x41, 0xFD, 0x10) in bus.writes
    assert watchdog.check(path, 1.0, factory, now=lambda: 1010, is_alive=lambda p: False) == 'INACTIVO'
    beat.close()
    assert not json.loads(path.read_text())['physical_active']


def test_calibration_api(tmp_path, monkeypatch):
    from app.main import app
    from app.motion import api
    from app.commissioning import api as commissioning
    robot = MotionController(ConfigStore(tmp_path / 'motion.json'))
    monkeypatch.setattr(api, 'robot', robot)
    monkeypatch.setattr(commissioning, 'ROOT', tmp_path)
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/local.servo-test-key').write_text('k' * 40)
    client = TestClient(app)
    token = robot.claim()
    h = {'X-Control-Token': token}
    assert client.post('/api/motion/config/joint/leg1_coxa', headers=h, json={'confirmed': True}).status_code == 409
    view = client.post('/api/motion/config/joint/leg1_coxa', headers=h, json={'sign': 1, 'confirmed': True}).json()
    assert view['config']['joints']['leg1_coxa']['confirmed']
    view = client.post('/api/motion/config/joint/leg1_coxa', headers=h, json={'trim_deg': 3}).json()
    assert not view['config']['joints']['leg1_coxa']['confirmed']  # cambiar trim exige reconfirmar
    view = client.post('/api/motion/config/joint/leg1_femur', headers=h,
                       json={'geo_min_deg': 82, 'approve_new_limits': True}).json()
    assert view['config']['joints']['leg1_femur']['new_limits_approved']
    assert client.post('/api/motion/config/joint/leg9_coxa', headers=h, json={}).status_code == 404
    assert client.post('/api/motion/config/mount/2', headers=h, json={'mount': 'actual', 'confirmed': True}).status_code == 409
    view = client.post('/api/motion/config/mount/2', headers=h, json={'mount': 'recomendado', 'confirmed': True}).json()
    assert view['config']['mounts'][1]['confirmed'] and view['config']['mounts'][1]['phi_tibia'] == 110.8
    assert client.post('/api/motion/config/battery', headers=h, json={'adc_verified': True}).status_code == 409
    adc = {'ctrl': {'channel': 0, 'full_scale_v': 15}, 'load': {'channel': 4, 'full_scale_v': 15}, 'adc_verified': True}
    assert client.post('/api/motion/config/battery', headers=h, json=adc).json()['config']['battery']['adc_verified']
    assert client.post('/api/motion/config/misc', headers=h, json={'floor_hip_height_mm': 55}).status_code == 200
    # Modo físico: sin clave → 403; con clave pero calibración incompleta → 409. Nunca abre I²C.
    assert client.post('/api/motion/mode', headers=h, json={'mode': 'FISICO'}).status_code == 403
    keyed = h | {'X-Servo-Key': 'k' * 40}
    response = client.post('/api/motion/mode', headers=keyed, json={'mode': 'FISICO'})
    assert response.status_code == 409 and 'bloqueado' in response.json()['detail']
    assert client.post('/api/motion/activate', headers=keyed, json={'group': 'leg1', 'supported': True}).status_code == 409
