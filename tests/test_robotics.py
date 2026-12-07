"""Drivers de sensores conservados (sin PWM) y trayectoria del Servo Test Center."""
import math

import pytest

from app.robotics.drivers import MemoryBus, channel_address, diagnose, MPU6050, ADS7830, Ultrasonic, LEDs
from app.robotics.servos import LEG_CHANNELS, Trajectory


def test_channel_mapping_matches_freenove_split():
    assert len({x for row in LEG_CHANNELS for x in row} | {28, 29}) == 20
    assert channel_address(0) == (0x41, 0)
    assert channel_address(15) == (0x41, 15)
    assert channel_address(16) == (0x40, 0)
    assert channel_address(31) == (0x40, 15)
    for n in (-1, 32, 1.5):
        with pytest.raises(ValueError):
            channel_address(n)


def test_diagnostic_no_pwm_writes():
    class Bus(MemoryBus):
        def read_byte(self, a): return 12
    bus = Bus(); bus.registers[0x68, 0x75] = 0x68
    result = diagnose(bus)
    assert result['0x68']['identity_verified']
    assert not result['0x40']['identity_verified']
    assert not bus.writes


def test_trajectory_velocity_and_acceleration():
    class Servo:
        max_velocity, max_acceleration = 5, 10
        def pulse(self, angle): return 1500
    servo = Servo()
    path = Trajectory(servo, 90, 110, 0)
    dt = .001
    angles = [path.at(i * dt)[0] for i in range(math.ceil(path.duration / dt) + 1)]
    velocity = [(b - a) / dt for a, b in zip(angles, angles[1:])]
    acceleration = [(b - a) / dt for a, b in zip(velocity, velocity[1:])]
    assert max(map(abs, velocity)) <= servo.max_velocity + .01
    assert max(map(abs, acceleration)) <= servo.max_acceleration + .1


def test_ultrasonic_unknown_and_sector_separation():
    u = Ultrasonic()
    for x in [None, float('nan'), 300]:
        assert u.process(x, 1)['cm'] is None
    assert u.process(None, 2)['status'] == 'NO_RESPONSE'
    assert u.process(80, 3, 0)['cm'] == 80
    assert u.process(20, 3.1, 30)['cm'] == 20
    with pytest.raises(RuntimeError):
        Ultrasonic.open()


def test_ultrasonic_does_not_reuse_an_echo_as_a_new_measurement():
    class EchoSensor:
        latest_echo = (1, 80)
    sensor = EchoSensor()
    ultrasonic = Ultrasonic(sensor)
    assert ultrasonic.read(1.1)['timestamp'] == 1
    assert ultrasonic.read(1.2)['timestamp'] == 1
    assert len(ultrasonic.samples) == 1
    sensor.latest_echo = (1.3, None)
    assert ultrasonic.read(1.3)['cm'] is None
    assert ultrasonic.read(1.4)['status'] == 'UNKNOWN'
    sensor.latest_echo = (1.5, 40)
    assert ultrasonic.read(1.5)['cm'] == 40
    assert ultrasonic.read(2.1)['cm'] is None


def test_imu_and_adc():
    imu = MPU6050(MemoryBus())
    assert imu.process([0, 0, 1], [0, 0, 0], 1)['roll'] == 0
    assert imu.process([0, 0, 1], [0, 0, 0], 1.05)['yaw'] is None
    imu.calibrate([([0, 0, 1], [.2, .1, 0])] * 50)
    assert imu.gyro_offset == pytest.approx([.2, .1, 0])
    with pytest.raises(ValueError):
        imu.calibrate([([.5, 0, 1], [0, 0, 0])] * 50)

    class ADCBus:
        def write_byte(self, a, c): self.command = c
        def read_byte(self, a): return 128
    bus = ADCBus(); adc = ADS7830(bus)
    assert adc.read(4)['voltage'] is None and bus.command == 0xA4
    adc.full_scale_v = 15
    assert adc.read(0)['voltage'] == pytest.approx(128 / 255 * 15)


def test_led_payload():
    class SPI:
        def xfer2(self, data, speed): self.data, self.speed = data, speed
    spi = SPI(); led = LEDs(2, spi=spi)
    led.set([255, 0, 0], .05)
    assert spi.speed == 6400000 and len(spi.data) == 80 + 7 * 3 * 8 + 80
    assert LEDs().set([0, 0, 0])['hardware'] == 'SIMULATED'
