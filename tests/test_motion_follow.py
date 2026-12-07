"""Fase 5: seguimiento en simulación con detecciones sintéticas (la cabeza no se mueve físicamente)."""
import time

import pytest

from app.motion.config import ConfigStore
from app.motion.controller import MotionController, State


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def person(pid, cx, height=200, y=None, width=80):
    top = 240 - height / 2 if y is None else y
    return {'class': 'person', 'id': pid, 'confidence': .9, 'center': {'x': cx, 'y': top + height / 2},
            'box': {'x': cx - width / 2, 'y': top, 'width': width, 'height': height}}


def vision(*people, fps=6.0, age=.15):
    return {'enabled': True, 'error': None, 'fps': fps, 'fps_sustained': fps, 'age_seconds': age,
            'frame_size': [640, 480], 'detections': list(people), 'head_target': {'enabled': False}}


@pytest.fixture
def rig(tmp_path):
    clock = Clock()
    robot = MotionController(ConfigStore(tmp_path / 'motion.json'), clock=clock)
    robot.config.motion.speed_factor = 1.0
    robot.rebuild()
    token = robot.claim()
    for _ in range(60):
        clock.now += .02
        robot.tick(clock.now)
    robot.arm(token)
    robot.posture = 'DE_PIE'
    robot.feet = robot.planner.neutral(0)
    robot.angles = robot.kin.inverse(robot.feet)
    return robot, clock, token


def run(robot, clock, seconds, v, dt=.02):
    end = clock.now + seconds
    while clock.now < end:
        clock.now += dt
        if robot.owner:
            robot.owner_expires = clock.now + 2
        robot.tick(clock.now, v)


@pytest.mark.parametrize('bad', [dict(fps=3.5), dict(age=.9), dict(fps=6, age=None)])
def test_cannot_start_with_slow_or_stale_vision(rig, bad):
    robot, clock, token = rig
    with pytest.raises(ValueError, match='No se puede seguir'):
        robot.follow_start(token, vision(person(1, 320), **bad))


def test_locks_most_centered_person_or_selected_one(rig):
    robot, clock, token = rig
    v = vision(person(1, 100), person(2, 330), person(3, 600))
    robot.follow_start(token, v)
    assert robot.follow.target_id == 2 and robot.state == State.SIGUIENDO
    robot.follow_stop(token)
    v['head_target'] = {'enabled': True, 'class': 'person', 'id': 3}
    robot.follow_start(token, v)
    assert robot.follow.target_id == 3


def test_head_aims_and_body_translates_toward_pan(rig):
    robot, clock, token = rig
    v = vision(person(7, 560, height=150))  # a la derecha de la imagen = derecha del robot
    robot.follow_start(token, v)
    run(robot, clock, 3, v)
    assert robot.follow.bearing < 0 and robot.head['head_pan'] < 90
    for _ in range(100):  # el ciclo se planifica en segundo plano (~0,3 s reales)
        run(robot, clock, .1, v)
        if robot.moving:
            break
        time.sleep(.05)
    assert robot.moving and robot.executor.plan.direction_deg < 0
    assert robot.state == State.SIGUIENDO


def test_slow_vision_stops_following(rig):
    robot, clock, token = rig
    v = vision(person(1, 320, height=150))
    robot.follow_start(token, v)
    run(robot, clock, .5, v)
    run(robot, clock, .2, vision(person(1, 320, height=150), fps=3.0))
    assert robot.state == State.INACTIVO and 'lenta' in robot.stop_reason


def test_arrives_at_one_meter_by_image_or_ultrasonic(rig):
    robot, clock, token = rig
    robot.follow_start(token, vision(person(1, 320, height=150)))
    run(robot, clock, .2, vision(person(1, 320, height=470, y=5)))  # 634·1700/470 ≈ 2,3 m → no
    assert robot.follow.active
    run(robot, clock, .2, vision(person(1, 320, height=480, y=0, width=200)))  # recortada: por ancho 1,27 m
    assert robot.follow.active and robot.follow.cropped
    run(robot, clock, .2, vision(person(1, 320, height=480, y=0, width=300)))  # 634·400/300 ≈ 0,85 m
    assert robot.state == State.INACTIVO and 'Llegó a 0.85' in robot.stop_reason
    robot.follow_start(token, vision(person(1, 320, height=150)))
    robot.sim_sensors.configure(robot.sim_sensors.state.model_copy(update={'free_distance_cm': 80}))
    run(robot, clock, 2, vision(person(1, 320, height=150)))
    assert robot.state == State.INACTIVO and 'Llegó a 0.80' in robot.stop_reason


def test_lost_and_doubtful_identity(rig):
    robot, clock, token = rig
    robot.follow_start(token, vision(person(1, 320, height=150)))
    run(robot, clock, .5, vision(person(9, 100, height=150)))
    assert robot.follow.active  # aún dentro del margen de 1 s
    run(robot, clock, .7, vision(person(9, 100, height=150)))
    assert robot.state == State.INACTIVO and 'perdida' in robot.stop_reason
    robot.follow_start(token, vision(person(1, 320, height=150)))
    run(robot, clock, .1, vision(person(1, 320, height=150), person(2, 330, height=150)))
    assert robot.state == State.INACTIVO and 'dudosa' in robot.stop_reason
    with pytest.raises(ValueError):
        robot.follow_resume(token, vision(person(1, 320)))  # volver exige el botón Seguir


def test_manual_command_cancels_following(rig):
    robot, clock, token = rig
    v = vision(person(1, 320, height=150))
    robot.follow_start(token, v)
    run(robot, clock, .5, v)
    robot.stop('prueba')
    while robot.moving:
        run(robot, clock, 1, v)
    robot.follow_start(token, v)
    robot.manual_step('atras', token)
    assert not robot.follow.active and robot.state == State.MANUAL


def test_distance_calibration_and_physical_requirement(rig):
    robot, clock, token = rig
    with pytest.raises(ValueError, match='completa'):
        robot.follow_calibrate(token, vision(person(1, 320, height=480, y=0)), 2)
    with pytest.raises(ValueError, match='exactamente'):
        robot.follow_calibrate(token, vision(person(1, 320), person(2, 500)), 2)
    focal = robot.follow_calibrate(token, vision(person(1, 320, height=300, y=90)), 2.0)
    assert focal == pytest.approx(2000 * 300 / 1700)
    assert robot.config.follow.distance_calibrated
