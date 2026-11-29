"""Un solo servo activo; no escrituras en constructor/diagnóstico.
Frecuencia por chip: no modificar mientras existan señales previas desconocidas.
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


class SingleServoDriver:
    def __init__(self, bus):
        self.bus = bus
        self.lock = threading.RLock()
        self.active = None
        self.prescale = 121
        self.frequency_hz = 25_000_000/(4096*(self.prescale+1))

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
