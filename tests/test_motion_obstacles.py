"""Fase 7: obstáculos en simulación (sensores simulados por dirección)."""
import time

import pytest

from app.motion.config import ConfigStore
from app.motion.controller import MotionController, State
from app.motion.sensors import SimObstacle


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def rig(tmp_path):
    clock = Clock()
    robot = MotionController(ConfigStore(tmp_path / 'motion.json'), clock=clock)
    robot.config.motion.speed_factor = 1.0
    robot.rebuild()
    token = robot.claim()
    run(robot, clock, 1.2)
    robot.arm(token)
    robot.posture = 'DE_PIE'
    robot.feet = robot.planner.neutral(0)
    robot.angles = robot.kin.inverse(robot.feet)
    return robot, clock, token


def run(robot, clock, seconds, v=None, dt=.02):
    end = clock.now + seconds
    while clock.now < end:
        clock.now += dt
        if robot.owner:
            robot.owner_expires = clock.now + 2
        robot.tick(clock.now, v)


def obstacles(robot, *items, free=250):
    robot.sim_sensors.configure(robot.sim_sensors.state.model_copy(update={
        'free_distance_cm': free, 'obstacles': [SimObstacle(**o) for o in items]}))


def test_manual_obstacle_scans_both_sides_and_waits(rig):
    robot, clock, token = rig
    obstacles(robot, dict(angle_deg=0, width_deg=20, distance_cm=30), dict(angle_deg=30, width_deg=10, distance_cm=40))
    run(robot, clock, 1)
    with pytest.raises(ValueError, match='Obstáculo a 30'):
        robot.manual_step('adelante', token)
    run(robot, clock, 8)
    result = robot.avoidance.result
    assert result['readings'] == {'derecha': 250, 'izquierda': 40}
    assert result['free'] == ['derecha'] and 'zona no vista' in result['note']
    assert robot.state == State.INACTIVO
    run(robot, clock, 5)
    assert not robot.moving  # en manual no se mueve solo


def test_head_points_to_direction_before_advancing(rig):
    robot, clock, token = rig
    robot.set_head(115, None)
    run(robot, clock, 2)
    robot.manual_step('adelante', token)
    assert robot.avoidance.phase == 'pending' and not robot.moving
    run(robot, clock, 2)
    assert robot.moving and abs(robot.head['head_pan'] - 90) < 1


def test_no_reading_while_pointing_cancels(rig):
    robot, clock, token = rig
    robot.set_head(115, None)
    run(robot, clock, 2)
    robot.manual_step('adelante', token)
    robot.sim_sensors.configure(robot.sim_sensors.state.model_copy(update={'ultrasonic_valid': False}))
    run(robot, clock, 3.5)
    assert not robot.moving and 'Sin lectura' in robot.stop_reason


def person(pid=1, cx=320, height=60):
    return {'class': 'person', 'id': pid, 'confidence': .9, 'center': {'x': cx, 'y': 240},
            'box': {'x': cx - 20, 'y': 240 - height / 2, 'width': 40, 'height': height}}


def vision():
    return {'enabled': True, 'error': None, 'fps': 6, 'fps_sustained': 6, 'age_seconds': .1,
            'frame_size': [640, 480], 'detections': [person()], 'head_target': {'enabled': False}}


def run_until(robot, clock, v, condition, seconds=600):
    end = clock.now + seconds
    while clock.now < end:
        run(robot, clock, .5, v)
        if condition():
            return
        time.sleep(.005)
    raise AssertionError('condición no alcanzada')


def test_following_takes_at_most_two_lateral_steps_then_gives_up(rig):
    robot, clock, token = rig
    obstacles(robot, dict(angle_deg=0, width_deg=20, distance_cm=25))
    v = vision()
    run(robot, clock, 1, v)
    robot.follow_start(token, v)
    run(robot, clock, 1, v)
    assert robot.state == State.EVITANDO and 'Obstáculo' in robot.stop_reason
    run_until(robot, clock, v, lambda: not robot.follow.active)
    assert robot.state == State.INACTIVO and 'Sin salida tras 2' in robot.follow.reason
    assert robot.avoidance.lateral_steps == 2


def test_following_resumes_when_front_clears(rig):
    robot, clock, token = rig
    obstacles(robot, dict(angle_deg=0, width_deg=20, distance_cm=25))
    v = vision()
    run(robot, clock, 1, v)
    robot.follow_start(token, v)
    run_until(robot, clock, v, lambda: robot.avoidance.phase == 'lateral')
    obstacles(robot)  # el obstáculo ya no está al frente tras el paso lateral
    run_until(robot, clock, v, lambda: robot.state == State.SIGUIENDO and robot.avoidance.phase is None)
    assert robot.follow.active and robot.avoidance.lateral_steps == 0


def test_no_free_side_stops_following(rig):
    robot, clock, token = rig
    obstacles(robot, free=25)
    v = vision()
    run(robot, clock, 1, v)
    robot.follow_start(token, v)
    run_until(robot, clock, v, lambda: not robot.follow.active)
    assert 'Sin salida' in robot.follow.reason and robot.state == State.INACTIVO
