"""Fase 6: gestos con puntos sintéticos de mano, filtro temporal, asociación y acciones en simulación."""
import math
import time

import pytest

from app.motion.config import ConfigStore, GestureParams
from app.motion.controller import MotionController, State
from app.motion.gestures import GestureFilter, classify, hand_owner

UP = (0, -1)


def finger(mcp, extended, direction=UP):
    dx, dy = direction
    if extended:
        pip = (mcp[0] + 3 * dx, mcp[1] + 3 * dy)
        dip = (mcp[0] + 5 * dx, mcp[1] + 5 * dy)
        tip = (mcp[0] + 7 * dx, mcp[1] + 7 * dy)
    else:
        pip = (mcp[0] + 2.5 * dx, mcp[1] + 2.5 * dy)
        dip = (mcp[0] + 1.5 * dx + .8, mcp[1] + 1.5 * dy + .8)
        tip = (mcp[0] - 1 * dx, mcp[1] - 1 * dy)
    return [mcp, pip, dip, tip]


def hand(index=True, middle=True, ring=True, pinky=True, thumb='out', ok=False, angle=0.0,
         wrist_px=(320, 300), unit_px=10):
    """Mano vertical (dedos hacia arriba en la imagen) rotada `angle` grados en sentido horario."""
    pts = [(0, 0)]
    thumb_tip = {'out': (-7, -6.5), 'in': (1, -5), 'pinch': (-4.3, -8.6)}[thumb]
    pts += [(-2, -2), (-3.5, -4), ((-3.5 + thumb_tip[0]) / 2, (-4 + thumb_tip[1]) / 2), thumb_tip]
    if ok:
        pts += [(-2, -8), (-2, -10.5), (-3, -10), (-4, -8.5)]  # índice curvado tocando el pulgar
    else:
        pts += finger((-2, -8), index)
    pts += finger((0, -8.5), middle) + finger((2, -8), ring) + finger((4, -7), pinky)
    a = math.radians(angle)
    rot = [(x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)) for x, y in pts]
    world = [{'x': x / 100, 'y': y / 100, 'z': 0.0} for x, y in rot]
    image = [{'x': (wrist_px[0] + x * unit_px) / 640, 'y': (wrist_px[1] + y * unit_px) / 480, 'z': 0.0} for x, y in rot]
    return image, world


@pytest.mark.parametrize('kwargs,expected', [
    (dict(), 'PALMA'),
    (dict(ok=True, thumb='pinch'), 'OK'),
    (dict(ring=False, pinky=False, thumb='in'), 'VICTORIA'),
    (dict(middle=False, ring=False, pinky=False, thumb='in', angle=90), 'DERECHA'),
    (dict(middle=False, ring=False, pinky=False, thumb='in', angle=-90), 'IZQUIERDA'),
    (dict(middle=False, ring=False, pinky=False, thumb='in', angle=180), 'ABAJO'),
    (dict(middle=False, ring=False, pinky=False, thumb='in'), 'ARRIBA'),
    (dict(index=False, middle=False, ring=False, pinky=False, thumb='in'), None),
])
def test_synthetic_gestures(kwargs, expected):
    image, world = hand(**kwargs)
    assert classify(image, world, .95) == expected


def test_low_confidence_and_incomplete_hand_are_ignored():
    image, world = hand()
    assert classify(image, world, .7) is None
    assert classify(image[:20], world[:20], .99) is None


def test_direction_is_unmirrored():
    # La persona, de frente al robot, apunta a SU derecha: en la imagen sin espejo el dedo va a la izquierda.
    image, world = hand(middle=False, ring=False, pinky=False, thumb='in', angle=-90)
    assert image[8]['x'] < image[5]['x']
    assert classify(image, world, .95) == 'IZQUIERDA'  # → el robot da un paso a SU izquierda


def test_temporal_filter_holds_frames_and_rearm():
    f = GestureFilter(GestureParams())
    assert f.update(0.0, 'PALMA', True, 1) is None
    assert f.update(0.2, 'PALMA', True, 1) is None          # mismo fotograma: no cuenta
    assert f.update(0.25, 'PALMA', True, 2) is None         # 2 fotogramas pero < 300 ms
    assert f.update(0.31, 'PALMA', True, 3) == 'PALMA'
    assert f.update(0.5, 'PALMA', True, 4) is None          # se ejecuta una vez
    f.update(0.6, None, False, None)
    assert f.update(1.0, 'OK', True, 5) is None             # mano retirada < 1,5 s: sigue enclavado
    f.update(1.1, None, False, None)
    f.update(2.7, None, False, None)
    assert f.update(2.8, 'OK', True, 6) is None
    assert f.update(3.2, 'OK', True, 7) is None             # 400 ms < 600 ms
    assert f.update(3.41, 'OK', True, 8) == 'OK'


def test_hand_association():
    target = {'id': 1, 'box': {'x': 200, 'y': 100, 'width': 200, 'height': 350}}
    other = {'id': 2, 'box': {'x': 500, 'y': 100, 'width': 120, 'height': 350}}
    image, _ = hand(wrist_px=(300, 300))
    h = {'points': image}
    assert hand_owner(h, [target, other], (640, 480), 1) == 'target'
    image, _ = hand(wrist_px=(560, 300), unit_px=4)
    assert hand_owner({'points': image}, [target, other], (640, 480), 1) == 'other'
    image, _ = hand(wrist_px=(40, 300), unit_px=4)
    assert hand_owner({'points': image}, [target, other], (640, 480), 1) is None


# --- acciones en el controlador ------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def person(pid, cx, height=150):
    return {'class': 'person', 'id': pid, 'confidence': .9, 'center': {'x': cx, 'y': 240},
            'box': {'x': cx - 60, 'y': 240 - height / 2, 'width': 120, 'height': height}}


def vision(*people):
    return {'enabled': True, 'error': None, 'fps': 6, 'fps_sustained': 6, 'age_seconds': .1,
            'frame_size': [640, 480], 'detections': list(people), 'head_target': {'enabled': False}}


def hands_status(stamp, gesture_kwargs=None, wrist=(320, 260), unit=4, enabled=True):
    if gesture_kwargs is None:
        return {'enabled': enabled, 'age_seconds': .05, 'frame_timestamp': stamp, 'hands': []}
    image, world = hand(wrist_px=wrist, unit_px=unit, **gesture_kwargs)
    label = classify(image, world, .95)
    return {'enabled': enabled, 'age_seconds': .05, 'frame_timestamp': stamp,
            'hands': [{'points': image, 'confidence': .95, 'gesture': label, 'gestures': [label] if label else []}]}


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


def show(robot, clock, seconds, v, gesture=None, **kw):
    end = clock.now + seconds
    while clock.now < end:
        clock.now += .1
        robot.owner_expires = clock.now + 2
        robot.tick(clock.now, v, hands_status(round(clock.now, 2), gesture, **kw))


def remove_hand(robot, clock, v):
    show(robot, clock, 1.7, v, None)


def wait_background(robot, clock, v, until):
    for _ in range(80):
        show(robot, clock, .1, v)
        if until():
            return
        time.sleep(.05)
    raise AssertionError('la acción en segundo plano no comenzó')


def test_palm_pauses_ok_resumes_victory_waves(rig):
    robot, clock, token = rig
    v = vision(person(1, 320))
    robot.follow_start(token, v)
    show(robot, clock, .5, v, dict())                 # ✋ de la persona fijada
    assert robot.state == State.PAUSADO_PALMA
    remove_hand(robot, clock, v)
    show(robot, clock, .9, v, dict(ok=True, thumb='pinch'))
    assert robot.state == State.SIGUIENDO and robot.follow.active
    remove_hand(robot, clock, v)
    robot.stop('quieto para la prueba')
    robot.follow_start(token, v)
    show(robot, clock, .9, v, dict(ring=False, pinky=False, thumb='in'))
    assert not robot.follow.active
    wait_background(robot, clock, v, lambda: robot.state == State.ACCION)
    assert robot.current['name'] == 'Gesto: saludar'


def test_pointing_and_height_only_when_idle(rig):
    robot, clock, token = rig
    v = vision()
    show(robot, clock, .9, v, dict(middle=False, ring=False, pinky=False, thumb='in', angle=90))
    wait_background(robot, clock, v, lambda: robot.moving)
    assert robot.state == State.MANUAL and robot.executor.plan.direction_deg == -90  # derecha del robot
    assert 'zona no vista' in robot.current['name']


def test_point_down_lowers_body(rig):
    robot, clock, token = rig
    v = vision()
    show(robot, clock, .9, v, dict(middle=False, ring=False, pinky=False, thumb='in', angle=180))
    wait_background(robot, clock, v, lambda: robot.moving)
    assert robot.current['name'] == 'Gesto: bajar'


def test_gestures_from_others_are_ignored_while_following(rig):
    robot, clock, token = rig
    v = vision(person(1, 200), person(2, 520))
    robot.follow_start(token, v)
    robot.follow.target_id = 1
    show(robot, clock, .9, v, dict(ok=True, thumb='pinch'), wrist=(520, 260))   # 👌 de la persona 2
    assert robot.gestures.ignored and robot.state == State.SIGUIENDO
    remove_hand(robot, clock, v)
    show(robot, clock, .5, v, dict(), wrist=(40, 260))                          # ✋ sin asociar: se acepta
    assert robot.state == State.PAUSADO_PALMA


def test_hands_disabled_means_no_gesture_processing(rig):
    robot, clock, token = rig
    v = vision(person(1, 320))
    robot.follow_start(token, v)
    show(robot, clock, 1, v, dict(), enabled=False)
    assert robot.state == State.SIGUIENDO and robot.gestures.last is None
