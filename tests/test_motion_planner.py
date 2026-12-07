"""Fase 2: marcha de una pata por vez y acciones, solo simulación."""
import math

import pytest

from app.motion.config import MotionConfig, effective_limits
from app.motion.executor import Executor
from app.motion.kinematics import Kinematics, MotionRejected
from app.motion.planner import DIRECTIONS, SAMPLES, Planner, _rigid, _to_world


@pytest.fixture(scope='module')
def planner():
    config = MotionConfig()
    return Planner(Kinematics(config), config, lambda n: effective_limits(config, n, False))


def run(planner, plan, dt=.02):
    """Ejecuta a 50 Hz y devuelve la velocidad articular máxima y los pies por instante."""
    executor, now, frames = Executor(), 0.0, []
    executor.start(plan, now)
    previous, worst = None, 0.0
    while executor.busy:
        now += dt
        feet, _ = executor.tick(now)
        angles = planner.angles(feet)  # valida límites en cada tick
        if previous:
            worst = max(worst, max(abs(angles[k] - previous[k]) for k in angles) / dt)
        previous = angles
        frames.append((now, feet))
    return worst, frames


@pytest.mark.parametrize('name', list(DIRECTIONS))
def test_every_direction_translates_without_turning_or_sliding(planner, name):
    angle = DIRECTIONS[name]
    feet = planner.neutral(0)
    plan = planner.cycle(feet, 0, angle)
    assert len(plan.segments) == 6 and {s.swing for s in plan.segments} == set(range(6))
    d = (20 * math.cos(math.radians(angle)), 20 * math.sin(math.radians(angle)))
    # Al final los pies vuelven a la postura neutral: el cuerpo avanzó d sin girar.
    for got, want in zip(plan.end_feet, feet):
        assert got == pytest.approx(want, abs=1e-6)
    # Los pies apoyados no resbalan: su posición en el mundo es constante en cada segmento.
    for k, seg in enumerate(plan.segments):
        for leg in range(6):
            if leg == seg.swing:
                continue
            start = _to_world(_rigid(k / 6, d, 0), seg.start[leg])
            end = _to_world(_rigid((k + 1) / 6, d, 0), seg.end[leg])
            assert start == pytest.approx(end, abs=1e-6)
        # Cinco apoyadas con margen del centro de masa.
        assert seg.min_margin >= planner.m.com_margin_mm


def test_turn_rotates_body_and_splits_cycles(planner):
    feet = planner.neutral(0)
    plan = planner.turn(feet, 0, 12)
    assert len(plan.segments) == 18  # 3 ciclos de 4°
    for got, want in zip(plan.end_feet, feet):
        assert got == pytest.approx(want, abs=1e-6)
    with pytest.raises(MotionRejected):
        planner.cycle(feet, 0, 0, 0, 11)


def test_speed_limit_and_joint_limits_during_execution(planner):
    feet = planner.neutral(0)
    for plan in (planner.cycle(feet, 0, 45), planner.turn(feet, 0, 5), planner.wave(feet, 0, 2),
                 planner.dance(feet, 0), planner.body_height(feet, 0, 15)):
        worst, _ = run(planner, plan)
        assert worst <= planner.speed_dps() * 1.08, plan.name


def test_speed_factor_changes_duration(planner):
    feet = planner.neutral(0)
    slow = planner.cycle(feet, 0, 0, speed=6).duration
    fast = planner.cycle(feet, 0, 0, speed=30).duration
    assert slow > 4 * fast


def test_step_and_height_limits(planner):
    feet = planner.neutral(0)
    with pytest.raises(MotionRejected):
        planner.cycle(feet, 0, 0, 31)
    with pytest.raises(MotionRejected):
        planner.body_height(feet, 0, 16)
    low = planner.body_height(feet, 0, -15)
    plan = planner.cycle(low.end_feet, -15, 0)
    assert 'reducida' in plan.note  # otra trayectoria válida, no recorte de ángulos


def test_unreachable_action_is_rejected_before_moving():
    config = MotionConfig()
    for mount in config.mounts:
        mount.phi_tibia = 154  # montaje actual: de pie exige tibia ~26°
    planner = Planner(Kinematics(config), config, lambda n: effective_limits(config, n, False))
    with pytest.raises(MotionRejected):
        planner.cycle(planner.neutral(0), 0, 0)
    with pytest.raises(MotionRejected):
        planner.stand_up_options()


def test_wave_lifts_front_leg_with_five_supports(planner):
    plan = planner.wave(planner.neutral(0), 0, 2, repetitions=2)
    airborne = [s for s in plan.segments if s.ends_airborne or s.starts_airborne]
    assert airborne and all(s.min_margin >= planner.m.com_margin_mm for s in airborne)
    with pytest.raises(MotionRejected):
        planner.wave(planner.neutral(0), 0, 0)


def test_stand_up_sequence_and_sit_down(planner):
    score, radius, path, segments, floor = planner.stand_up_options()
    assert score >= 0 and floor[0][2] == -planner.m.floor_hip_height_mm
    plan = planner.stand_up(floor)
    assert plan.end_feet[0] == pytest.approx(planner.neutral(0)[0])
    sit = planner.sit_down(planner.neutral(0), 0)
    assert sit.end_posture == 'PISO' and sit.end_feet[0] == pytest.approx(floor[0])


def test_stop_finishes_the_lifted_leg_then_holds(planner):
    plan = planner.steps(planner.neutral(0), 0, 0, cycles=2)
    executor = Executor()
    executor.start(plan, 0)
    seg = plan.segments[0]
    now = seg.duration * .5
    executor.tick(now)
    assert executor.airborne(now)
    executor.request_stop()
    assert len(executor.plan.segments) == 1
    while executor.busy:
        now += .02
        feet, _ = executor.tick(now)
    ground = min(p[2] for p in feet)
    assert all(abs(p[2] - ground) < 1e-6 for p in feet)  # todas apoyadas
    assert feet[5] == pytest.approx(seg.end[5])  # la pata 6 terminó de apoyar


def test_stop_during_wave_lands_the_leg(planner):
    plan = planner.wave(planner.neutral(0), 0, 3)
    executor = Executor()
    executor.start(plan, 0)
    now = sum(s.duration for s in plan.segments[:3]) + .1
    executor.tick(now)
    executor.request_stop(planner.land)
    last = executor.plan.segments[-1]
    assert last.label == 'STOP: apoyar pata' and not last.ends_airborne
    assert len(executor.plan.segments) < len(plan.segments)
    # Sin aterrizaje posible, continúa el plan original solo hasta apoyar.
    fallback = Executor()
    fallback.start(plan, 0)
    fallback.tick(now)
    fallback.request_stop(lambda *a: (_ for _ in ()).throw(MotionRejected('x')))
    assert not fallback.plan.segments[-1].ends_airborne


def test_tripod_cannot_be_enabled():
    with pytest.raises(ValueError):
        MotionConfig(motion=dict(tripod_enabled=True))


def test_samples_cover_every_segment(planner):
    assert SAMPLES >= 32
