"""Único módulo que escribe a los PCA9685 reales.

`SingleServoDriver` (Servo Test Center, un canal) y `MultiServoDriver` (marcha y
cabeza) comparten la inspección de registros y se usan sobre `HardwareSession`,
cuyo flock garantiza un solo dueño del bus a la vez, incluso entre procesos.
Ninguna escritura en constructores ni en diagnóstico. La frecuencia de un chip no
se modifica mientras tenga señales previas desconocidas.
"""
from pathlib import Path
import fcntl
import math
import threading
import time
from ..robotics.drivers import diagnose


class HardwareSession:
    def __init__(self, lock_path):
        self.lock_file = None
        self.bus = None
        try:
            Path(lock_path).parent.mkdir(parents=True,exist_ok=True)
            self.lock_file = Path(lock_path).open('a')
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not Path('/dev/i2c-1').exists():
                raise OSError('/dev/i2c-1 no existe; habilitar I²C antes del diagnóstico')
            from smbus2 import SMBus
            self.bus = SMBus(1)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.bus is not None:
            self.bus.close()
            self.bus = None
        if self.lock_file is not None:
            self.lock_file.close()
            self.lock_file = None


class _PcaInspector:
    prescale = 121  # 25 MHz / 4096 / 50 Hz

    def inspect(self):
        with self.lock:
            result = diagnose(self.bus)
            for address in (0x40, 0x41):
                if not result[hex(address)]['responded']:
                    continue
                registers = []
                for channel in range(16):
                    values = [self.bus.read_byte_data(address, 6+4*channel+i) for i in range(4)]
                    on = values[0] | (values[1] & 15) << 8
                    off = values[2] | (values[3] & 15) << 8
                    quiet = bool(values[3] & 16) or (not values[1] & 16 and on == off == 0)
                    registers.append(dict(channel=channel, quiet=quiet, registers=values))
                result[hex(address)]['channels'] = registers
                result[hex(address)]['prescale'] = self.bus.read_byte_data(address, 0xFE)
                result[hex(address)]['mode2'] = self.bus.read_byte_data(address, 1)
            return result

    def assert_quiet(self):
        result = self.inspect()
        for address in (0x40, 0x41):
            chip = result[hex(address)]
            if not chip['responded']:
                raise OSError(f'PCA {address:#x} no responde')
            if any(not c['quiet'] for c in chip['channels']):
                raise ValueError('PWM previo/desconocido: cortar LOAD y revisar; no se sobrescribe automáticamente')
            if chip['value'] & 0x40 or chip['mode2'] & 0x10:
                raise ValueError('Reloj externo/inversión inesperados: revisión manual necesaria')
        return result

    def _init_chip(self, address):
        """Inicializa un chip ya verificado como silencioso: FULL_OFF por canal y 50 Hz."""
        for channel in range(16):
            self.bus.write_byte_data(address, 9+channel*4, 0x10)
        self.bus.write_byte_data(address, 0, 0x30)  # AI + SLEEP, sin ALLCALL
        self.bus.write_byte_data(address, 1, 0x04)  # no invertido, salida totem-pole
        self.bus.write_byte_data(address, 0xFE, self.prescale)
        self.bus.write_byte_data(address, 0, 0x20)
        time.sleep(.005)
        self.bus.write_byte_data(address, 0, 0xA0)
        if self.bus.read_byte_data(address, 0xFE) != self.prescale:
            raise OSError('No se pudo verificar frecuencia PWM')

    def _ticks(self, pulse):
        if not math.isfinite(pulse) or not 500 <= pulse <= 2500:
            raise ValueError('Pulso inválido')
        return round(pulse*25/(self.prescale+1))


class SingleServoDriver(_PcaInspector):
    def __init__(self, bus):
        self.bus = bus
        self.lock = threading.RLock()
        self.active = None
        self.frequency_hz = 25_000_000/(4096*(self.prescale+1))

    def activate_reference(self, servo, cancelled):
        with self.lock:
            if self.active is not None:
                raise ValueError('Solo se admite un servo activo')
            pulse = servo.pulse(servo.reference_angle)
            self.assert_quiet()
            if cancelled():
                raise RuntimeError('Autorización cancelada')
            address = servo.address
            # Todos ya estaban inactivos según lectura. FULL_OFF individual queda conservado.
            for channel in range(16):
                self.bus.write_byte_data(address, 9+channel*4, 0x10)
            self.bus.write_byte_data(address, 0, 0x30)  # AI + SLEEP, sin ALLCALL
            self.bus.write_byte_data(address, 1, 0x04)  # no invertido, salida totem-pole
            self.bus.write_byte_data(address, 0xFE, self.prescale)
            self.bus.write_byte_data(address, 0, 0x20)
            time.sleep(.005)
            self.bus.write_byte_data(address, 0, 0xA0)
            if self.bus.read_byte_data(address, 0xFE) != self.prescale:
                raise OSError('No se pudo verificar frecuencia PWM')
            if cancelled():
                raise RuntimeError('Cancelado antes del primer pulso; canales siguen FULL_OFF')
            self.active = (address, servo.channel)
            self.write(servo, pulse)

    def write(self, servo, pulse):
        with self.lock:
            if self.active != (servo.address, servo.channel):
                raise ValueError('Intento de controlar un segundo canal')
            if not math.isfinite(pulse) or not servo.pulse_min <= pulse <= servo.pulse_max:
                raise ValueError('Pulso inválido')
            ticks = round(pulse*25/(self.prescale+1))
            self.bus.write_i2c_block_data(servo.address, 6+servo.channel*4, [0, 0, ticks & 255, ticks >> 8])

    def check_connection(self):
        with self.lock:
            for address in (0x40, 0x41):
                mode = self.bus.read_byte_data(address, 0)
                if self.active and address == self.active[0] and mode & 0x30 != 0x20:
                    raise OSError('Modo PWM inesperado o controlador reiniciado')
            if self.active and self.bus.read_byte_data(self.active[0], 0xFE) != self.prescale:
                raise OSError('Frecuencia cambiada por otro controlador o reinicio del PCA')

    def disable_selected(self):
        with self.lock:
            if self.active is not None:
                address, channel = self.active
                self.bus.write_byte_data(address, 9+channel*4, 0x10)
                self.active = None


class MultiServoDriver(_PcaInspector):
    """Marcha y cabeza: varios canales, solo tras activación explícita por grupo."""

    def __init__(self, bus):
        self.bus = bus
        self.lock = threading.RLock()
        self.active = set()          # canales lógicos con señal
        self.initialized = set()     # chips configurados por este dueño
        self.last = {}

    @staticmethod
    def _address(logical):
        from ..robotics.drivers import channel_address
        return channel_address(logical)

    def activate(self, pulses):
        """Primer pulso de un grupo. Un chip sin inicializar debe estar completamente en silencio."""
        with self.lock:
            ticks = {logical: self._ticks(pulse) for logical, pulse in pulses.items()}
            for address in sorted({self._address(l)[0] for l in ticks} - self.initialized):
                chip = self.inspect()[hex(address)]
                if not chip['responded']:
                    raise OSError(f'PCA {address:#x} no responde')
                if any(not c['quiet'] for c in chip['channels']):
                    raise ValueError('PWM previo/desconocido en el chip: corta LOAD y revisa; no se sobrescribe')
                if chip['value'] & 0x40 or chip['mode2'] & 0x10:
                    raise ValueError('Reloj externo/inversión inesperados: revisión manual necesaria')
                self._init_chip(address)
                self.initialized.add(address)
            for logical, value in ticks.items():
                self._write(logical, value)
                self.active.add(logical)

    def _write(self, logical, ticks):
        address, channel = self._address(logical)
        if self.last.get(logical) == ticks:
            return
        self.bus.write_i2c_block_data(address, 6+channel*4, [0, 0, ticks & 255, ticks >> 8])
        self.last[logical] = ticks

    def write(self, pulses):
        with self.lock:
            unknown = set(pulses) - self.active
            if unknown:
                raise ValueError(f'Canales sin activar: {sorted(unknown)}')
            for logical, pulse in pulses.items():
                self._write(logical, self._ticks(pulse))

    def disable_all(self):
        """FULL_OFF colectivo en ambos chips (ALL_LED_OFF_H)."""
        with self.lock:
            self.emergency_cut()

    def emergency_cut(self):
        """Sin tomar el lock: lo usa el watchdog si el ciclo quedó bloqueado."""
        errors = []
        for address in (0x40, 0x41):
            try:
                self.bus.write_byte_data(address, 0xFD, 0x10)
            except OSError as exc:
                errors.append(f'{address:#x}: {exc}')
        self.active.clear()
        self.last.clear()
        if errors:
            raise OSError('Corte incompleto: ' + '; '.join(errors) + '. Usa el corte físico LOAD')

    def check_connection(self):
        with self.lock:
            for address in self.initialized:
                if self.bus.read_byte_data(address, 0) & 0x30 != 0x20 or self.bus.read_byte_data(address, 0xFE) != self.prescale:
                    raise OSError('Modo o frecuencia PWM inesperados: controlador reiniciado u otro dueño')
