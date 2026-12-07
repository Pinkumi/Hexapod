"""Modo adc de check_peripherals: solo lectura sobre un bus falso; nunca escribe en los PCA9685."""
import importlib.util

from app.robotics.drivers import MemoryBus


class Bus(MemoryBus):
    raws = {0: 136, 4: 140}

    def write_byte(self, address, command):
        assert address == 0x48
        self.command = command

    def read_byte(self, address):
        channel = next(c for c in range(8) if 0x84 | (((c << 2 | c >> 1) & 7) << 4) == self.command)
        return self.raws.get(channel, 3)


class Session:
    def __init__(self, bus):
        self.bus, self.closed = bus, False

    def close(self):
        self.closed = True


def test_adc_mode_reads_and_suggests_scale():
    spec = importlib.util.spec_from_file_location('check_peripherals', 'scripts/check_peripherals.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    bus = Bus()
    session = Session(bus)
    result = module.check_adc(15, ctrl_v=8.0, load_v=8.2, session_factory=lambda: session)
    assert session.closed and not bus.writes  # ningún registro escrito en ningún chip
    assert result['channels'][0]['raw'] == 136 and result['channels'][0]['volts_with_scale'] == round(136 / 255 * 15, 3)
    assert result['full_scale_suggestions']['ctrl']['full_scale_if_channel'][0] == round(8.0 * 255 / 136, 3)
    assert result['passed']
