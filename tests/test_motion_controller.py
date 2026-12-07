"""Fase 3: estados, seguridad y API en simulación (reloj falso, sin hilos)."""
import pytest
from fastapi.testclient import TestClient

from app.motion.config import ConfigStore
from app.motion.controller import MotionController, State
from app.motion.sensors import SimSensorState


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def run(robot, clock, seconds, dt=.02, each=None):
    end = clock.now + seconds
    while clock.now < end:
        clock.now += dt
        if each:
            each()
        robot.tick(clock.now)


def until_idle(robot, clock, limit=400):
    """Avanza hasta terminar el plan; renueva el lease como lo hace el navegador."""
    run_for = 0
    while robot.moving and run_for < limit:
        if robot.owner:
            robot.claim(robot.owner)
        run(robot, clock, 1)
        run_for += 1
    assert not robot.moving


@pytest.fixture
def rig(tmp_path):
    clock = Clock()
    robot = MotionController(ConfigStore(tmp_path / 'motion.json'), clock=clock)
    robot.config.motion.speed_factor = 1.0  # pruebas más cortas; el límite de 30°/s sigue vigente
    robot.rebuild()
    return robot, clock


def standing(robot, clock):
    token = robot.claim()
    run(robot, clock, 1.2)
    robot.arm(token)
    robot.posture = 'DE_PIE'
    robot.feet = robot.planner.neutral(0)
    robot.angles = robot.kin.inverse(robot.feet)
    return token


def sensors(robot, **changes):
    robot.sim_sensors.configure(robot.sim_sensors.state.model_copy(update=changes))


def test_starts_disarmed_in_simulation_on_the_floor(rig):
    robot, clock = rig
    assert robot.state == State.DESARMADO and robot.mode_name == 'SIMULACION' and not robot.armed
    assert robot.posture == 'PISO' and robot.output.writes == 0
    with pytest.raises(ValueError):
        robot.manual_step('adelante', robot.claim())


def test_stand_up_then_tap_one_step(rig):
    robot, clock = rig
    token = robot.claim()
    run(robot, clock, 1.2)
    robot.arm(token)
    robot.request_action('levantarse', {}, token)
    assert robot.state == State.ACCION
    until_idle(robot, clock)
    assert robot.posture == 'DE_PIE' and robot.state == State.INACTIVO
    token = robot.claim(token)
    robot.manual_step('adelante', token)
    assert robot.state == State.MANUAL
    until_idle(robot, clock)
    assert robot.state == State.INACTIVO and robot.at_neutral()


def test_hold_stops_500ms_after_the_web_goes_silent(rig):
    robot, clock = rig
    token = standing(robot, clock)
    robot.manual_step('adelante', token, hold=True)
    heartbeat = lambda: robot.manual_step('adelante', token, hold=True) if round(clock.now * 50) % 7 == 0 else None
    run(robot, clock, 3, each=heartbeat)
    assert robot.moving and not robot.executor.stopping
    run(robot, clock, .56)  # la web deja de enviar
    assert robot.executor.stopping and '500 ms' in robot.stop_reason
    until_idle(robot, clock)
    ground = min(p[2] for p in robot.feet)
    assert all(abs(p[2] - ground) < 1e-6 for p in robot.feet)


def test_stop_in_the_middle_of_a_step_lands_and_holds(rig):
    robot, clock = rig
    token = standing(robot, clock)
    robot.manual_step('izquierda', token)
    first = robot.executor.segment
    run(robot, clock, first.duration / 2)
    assert robot.executor.airborne(clock.now)
    robot.stop('prueba')
    until_idle(robot, clock)
    assert robot.state == State.INACTIVO and robot.posture == 'DE_PIE'
    assert robot.feet[first.swing] == pytest.approx(first.end[first.swing])


def test_two_clients_cannot_control_at_once(rig):
    robot, clock = rig
    a = robot.claim()
    with pytest.raises(ValueError):
        robot.claim()
    with pytest.raises(ValueError):
        robot.arm('otro')
    run(robot, clock, robot.config.safety.lease_s + .1)
    b = robot.claim()
    assert b != a
    with pytest.raises(ValueError):
        robot.check_owner(a)


def test_lease_expiry_stops_manual_motion(rig):
    robot, clock = rig
    token = standing(robot, clock)
    robot.manual_step('adelante', token)
    run(robot, clock, robot.config.safety.lease_s + .1)
    assert robot.owner is None and robot.executor.stopping


def test_low_battery_warn_brief_dip_and_critical_crouch(rig):
    robot, clock = rig
    token = standing(robot, clock)
    sensors(robot, load_v=6.95)
    run(robot, clock, 1.5)
    assert robot.battery.status['load'] == 'BAJA'
    sensors(robot, load_v=6.0)          # caída breve: se filtra
    run(robot, clock, .3)
    sensors(robot, load_v=7.6)
    run(robot, clock, 1.5)
    assert not robot.battery.latched
    sensors(robot, load_v=6.7)          # crítica sostenida
    run(robot, clock, 4.5)
    assert robot.battery.latched == 'load' and robot.state == State.BLOQUEADO
    until_idle(robot, clock, 900)
    assert robot.posture == 'PISO'
    token = robot.claim()
    with pytest.raises(ValueError):
        robot.request_action('levantarse', {}, token)
    sensors(robot, load_v=7.1)
    run(robot, clock, 1.5)
    with pytest.raises(ValueError):
        robot.reset(token)               # 7,1 V no basta para rearmar
    sensors(robot, load_v=7.4)
    run(robot, clock, 1.5)
    robot.reset(robot.claim(token))
    assert robot.state == State.DESARMADO and not robot.battery.latched


def test_ctrl_low_crouches_then_asks_to_power_off(rig):
    robot, clock = rig
    standing(robot, clock)
    sensors(robot, ctrl_v=6.5)
    run(robot, clock, 4.5)
    assert robot.battery.latched == 'ctrl' and 'Raspberry' in robot.notice
    until_idle(robot, clock, 900)
    assert robot.posture == 'PISO' and 'Apaga la Raspberry' in robot.notice


def test_load_minimum_is_recorded_per_motion(rig):
    robot, clock = rig
    token = standing(robot, clock)
    sensors(robot, load_v=7.9, load_sag_v=.4)
    run(robot, clock, 1.2)
    robot.manual_step('adelante', token)
    until_idle(robot, clock)
    assert robot.battery.last_motion_min_load == pytest.approx(7.5)


@pytest.mark.parametrize('change', [dict(load_valid=False), dict(ctrl_v=None), dict(load_v=11.5)])
def test_invalid_battery_reading_blocks_start(rig, change):
    robot, clock = rig
    token = standing(robot, clock)
    sensors(robot, **change)
    run(robot, clock, robot.config.battery.stale_seconds + .5)
    with pytest.raises(ValueError, match='batería|Batería'):
        robot.manual_step('adelante', robot.claim(token))


def test_invalid_ultrasonic_never_means_clear(rig):
    robot, clock = rig
    token = standing(robot, clock)
    sensors(robot, ultrasonic_valid=False)
    run(robot, clock, 1)
    with pytest.raises(ValueError, match='distancia'):
        robot.manual_step('adelante', robot.claim(token))
    # Hacia atrás la cabeza no ve: se permite solo un paso corto marcado como zona no vista.
    robot.manual_step('atras', robot.claim(token))
    assert robot.manual['seen'] is False and robot.direction_info(180)['length'] == robot.config.motion.unseen_step_mm


def test_obstacle_refuses_and_stops_forward(rig):
    robot, clock = rig
    token = standing(robot, clock)
    sensors(robot, free_distance_cm=30)
    run(robot, clock, 1)
    with pytest.raises(ValueError, match='Obstáculo'):
        robot.manual_step('adelante', robot.claim(token))
    assert robot.state == State.EVITANDO
    run(robot, clock, 8)  # mira a la derecha y a la izquierda, no se mueve solo
    assert robot.state == State.INACTIVO and not robot.moving
    sensors(robot, free_distance_cm=200)
    run(robot, clock, 1)
    robot.manual_step('adelante', robot.claim(token))
    renew = lambda: robot.owner and robot.claim(robot.owner)
    run(robot, clock, 3, each=renew)
    assert robot.moving
    sensors(robot, free_distance_cm=20)
    run(robot, clock, 1, each=renew)
    assert robot.executor.stopping and 'Obstáculo' in robot.stop_reason


def test_tilt_stops_and_blocks(rig):
    robot, clock = rig
    token = standing(robot, clock)
    robot.manual_step('adelante', token)
    sensors(robot, roll_deg=25)
    run(robot, clock, .1)
    assert robot.state == State.BLOQUEADO and robot.executor.stopping
    sensors(robot, roll_deg=0, imu_available=True)


def test_imu_unavailable_does_not_block(rig):
    robot, clock = rig
    token = standing(robot, clock)
    sensors(robot, imu_available=False, roll_deg=45)
    run(robot, clock, .2)
    robot.manual_step('adelante', robot.claim(token))


def test_emergency_cuts_outputs_and_needs_reset(rig):
    robot, clock = rig
    token = standing(robot, clock)
    robot.manual_step('adelante', token)
    run(robot, clock, .5)
    robot.emergency_stop('prueba')
    assert robot.output.cut and robot.state == State.BLOQUEADO and not robot.moving
    with pytest.raises(ValueError):
        robot.arm(robot.claim(token))
    robot.reset(robot.claim(token))
    robot.arm(robot.claim(token))
    assert robot.state == State.INACTIVO


def test_servo_test_center_blocks_arming(rig):
    robot, clock = rig
    robot.external_blocker = lambda: True
    with pytest.raises(ValueError, match='Servo Test Center'):
        robot.arm(robot.claim())


def test_action_validation_and_turn(rig):
    robot, clock = rig
    token = standing(robot, clock)
    with pytest.raises(ValueError):
        robot.request_action('girar', {'degrees': 400}, token)
    robot.request_action('girar', {'degrees': -5}, token)
    assert robot.state == State.ACCION
    with pytest.raises(ValueError, match='curso'):
        robot.request_action('bailar', {}, token)
    until_idle(robot, clock)
    robot.request_action('subir', {}, robot.claim(token))
    until_idle(robot, clock)
    assert robot.body_dz == pytest.approx(5)


def test_api_flow_and_stop_without_lease():
    from app.main import app
    with TestClient(app) as client:
        token = client.post('/api/control/claim', json={}).json()['token']
        headers = {'X-Control-Token': token}
        assert client.post('/api/control/claim', json={}).status_code == 409
        assert client.post('/api/motion/arm').status_code == 409
        assert client.post('/api/motion/arm', headers=headers).json()['state'] == 'INACTIVO'
        assert client.post('/api/motion/step', headers=headers, json={'direction': 'arriba'}).status_code == 422
        assert client.post('/api/motion/settings', headers=headers, json={'speed_factor': 3}).status_code == 422
        assert client.post('/api/motion/action', headers=headers, json={'name': 'volar'}).status_code == 422
        assert client.post('/api/motion/stop').status_code == 200
        state = client.post('/api/motion/emergency').json()
        assert state['emergency'] and state['state'] == 'BLOQUEADO'
        with client.websocket_connect('/ws/telemetry') as ws:
            telemetry = ws.receive_json()
            assert telemetry['motion']['mode'] == 'SIMULACION'
        assert client.post('/api/motion/reset', headers=headers).json()['state'] == 'DESARMADO'
        sim = SimSensorState(load_v=6.9).model_dump()
        assert client.post('/api/motion/sim/sensors', headers=headers, json=sim).status_code == 200
