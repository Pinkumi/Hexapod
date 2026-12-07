"""Fase 1: geometría, cinemática, límites, configuración y salida simulada."""
import json
import math
import random

import pytest

from app.motion.config import (ALL_JOINTS, LOGICAL_CHANNELS, ConfigStore, MotionConfig, effective_limits,
                               physical_blockers)
from app.motion.kinematics import Kinematics, MotionRejected, support_margin
from app.motion.output import SimulatedOutput
from app.robotics.drivers import channel_address


@pytest.fixture
def kin():
    return Kinematics(MotionConfig())


@pytest.mark.parametrize('r,z,phi,expected', [
    (133, -135.2, 113, (90, 90, 90)),
    (116, -121, 113, (90, 104, 67)),
    (116, -121, 110.8, (90, 104, 69.2)),
    (116, -121, 154, (90, 104, 26)),
])
def test_plan_cases(kin, r, z, phi, expected):
    result = kin.leg_inverse(r, 0, z, phi)
    for got, want in zip(result, expected):
        assert got == pytest.approx(want, abs=.25)


def test_forward_inverse_round_trip(kin):
    rng = random.Random(7)
    checked = 0
    for _ in range(400):
        r, t, z = rng.uniform(70, 200), rng.uniform(-60, 60), rng.uniform(-170, -40)
        phi = rng.choice((113, 110.8))
        try:
            angles = kin.leg_inverse(r, t, z, phi)
        except MotionRejected:
            continue
        back = kin.leg_forward(*angles, phi)
        assert back == pytest.approx((r, t, z), abs=1e-6)
        checked += 1
    assert checked > 200


def test_body_round_trip_and_standing_pose(kin):
    feet = kin.stand_feet()
    angles = kin.solve(feet, lambda n: effective_limits(kin.config, n, False))
    for i in range(1, 7):
        assert angles[f'leg{i}_coxa'] == pytest.approx(90)
        assert angles[f'leg{i}_femur'] == pytest.approx(104, abs=.1)
        assert angles[f'leg{i}_tibia'] == pytest.approx(69.2, abs=.1)
    flat = [v for p in kin.forward(angles) for v in p]
    assert flat == pytest.approx([v for p in feet for v in p])


def test_frame_left_legs_and_front(kin):
    feet = kin.stand_feet()
    # X hacia la cabeza (entre patas 3 y 4), Y a la izquierda: patas 1-3 a la izquierda.
    assert all(feet[i][1] > 0 for i in range(3)) and all(feet[i][1] < 0 for i in range(3, 6))
    assert feet[2][0] > 0 and feet[3][0] > 0 and feet[0][0] < 0 and feet[5][0] < 0
    # Mover el pie de la pata 3 en sentido antihorario (t > 0) aumenta su coxa geométrica.
    hip = kin.hips[2]
    angles = kin.leg_inverse(*hip.to_leg(*hip.to_body(116, 10, -121)), 110.8)
    assert angles[0] > 90


@pytest.mark.parametrize('point', [(400, 0, -121), (52, 0, 0), (116, 0, math.nan), (0, 0, -121)])
def test_unreachable_is_rejected(kin, point):
    with pytest.raises(MotionRejected):
        kin.leg_inverse(*point, 110.8)


def test_out_of_limits_rejects_whole_pose_without_clipping(kin):
    feet = kin.stand_feet()
    feet[4] = (feet[4][0], feet[4][1], -70)  # femur muy alto en la pata 5
    with pytest.raises(MotionRejected) as error:
        kin.solve(feet, lambda n: effective_limits(kin.config, n, False))
    assert 'leg5' in str(error.value)


def test_logical_channels_follow_freenove_split():
    assert len(set(LOGICAL_CHANNELS.values())) == 20
    assert channel_address(LOGICAL_CHANNELS['head_pan']) == (0x40, 13)
    assert channel_address(LOGICAL_CHANNELS['head_tilt']) == (0x40, 12)
    assert channel_address(LOGICAL_CHANNELS['leg3_tibia']) == (0x40, 15)
    assert channel_address(LOGICAL_CHANNELS['leg1_coxa']) == (0x41, 15)


def test_physical_limits_use_current_until_approved():
    config = MotionConfig()
    joint = config.joints['leg1_femur']
    assert effective_limits(config, 'leg1_femur', True)[0] == math.inf  # sin signo: vacío
    joint.sign = -1
    low, high = effective_limits(config, 'leg1_femur', True)
    assert (low, high) == pytest.approx((60, 130))  # servo 50–120 con signo −1
    joint.new_limits_approved = True
    assert effective_limits(config, 'leg1_femur', True) == pytest.approx((80, 135))
    joint.pulse_min_us = 1100  # servo ≥ 50° → geométrico ≤ 130° con signo −1: el pulso manda
    assert effective_limits(config, 'leg1_femur', True) == pytest.approx((80, 130))
    assert effective_limits(config, 'leg1_femur', False) == (80, 135)


def test_physical_locked_by_default_and_unlock_conditions():
    config = MotionConfig()
    reasons = physical_blockers(config)
    assert any('tibia' in r for r in reasons) and any('signo' in r for r in reasons) and any('ADC' in r for r in reasons)
    for mount in config.mounts:
        mount.confirmed = True
    for name in ALL_JOINTS:
        config.joints[name].sign = 1
        config.joints[name].confirmed = True
    config.battery = config.battery.model_validate(dict(
        ctrl=dict(channel=0, full_scale_v=15), load=dict(channel=4, full_scale_v=15), adc_verified=True))
    assert physical_blockers(config) == []
    config.mounts[2].phi_tibia = 154
    assert physical_blockers(config)


def test_config_store_seeds_from_mapping_but_never_sign(tmp_path):
    mapping = {'servos': {name: dict(reference_angle=90, reference_us=1490, us_per_degree=10, minimum=50,
                                     maximum=120, pulse_min=1000, pulse_max=2000, inverted=True)
                          for name in ALL_JOINTS}}
    (tmp_path / 'map.json').write_text(json.dumps(mapping))
    store = ConfigStore(tmp_path / 'motion.json', tmp_path / 'map.json')
    joint = store.config.joints['leg2_tibia']
    assert joint.pulse_at_90_us == 1490 and joint.sign is None and not joint.confirmed
    store.apply(lambda c: setattr(c.mounts[0], 'confirmed', True))
    again = ConfigStore(tmp_path / 'motion.json')
    assert again.config.mounts[0].confirmed and again.error is None
    with pytest.raises(ValueError):
        store.apply(lambda c: setattr(c.joints['leg1_coxa'], 'confirmed', True))  # sin signo
    assert not ConfigStore(tmp_path / 'motion.json').config.joints['leg1_coxa'].confirmed
    (tmp_path / 'motion.json').write_text('{"schema_version": 1, "mounts": "x"}')
    broken = ConfigStore(tmp_path / 'motion.json')
    assert broken.error and physical_blockers(broken.config)


def test_simulated_output_records_without_hardware():
    out = SimulatedOutput()
    config = MotionConfig()
    out.write({'leg1_coxa': 95.0}, config)
    assert out.pulses['leg1_coxa'] == pytest.approx(1550)
    out.disable_all()
    assert out.cut and not out.enabled
    with pytest.raises(ValueError):
        out.write({'leg9_coxa': 90}, config)


def test_support_margin():
    square = [(-100, -100), (100, -100), (100, 100), (-100, 100)]
    assert support_margin(square) == pytest.approx(100)
    assert support_margin(square, (150, 0)) < 0
    assert support_margin(square[:2]) == -math.inf
