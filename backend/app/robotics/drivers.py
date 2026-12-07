"""Protocolos propios. Buses inyectados; ningún constructor abre hardware.

Los drivers físicos se pueden usar en las pruebas locales de periféricos.
"""
import math
import time
from collections import deque
from statistics import median, pstdev


class MemoryBus:
    simulated = True

    def __init__(self):
        self.registers = {}
        self.writes = deque(maxlen=256)

    def write_byte_data(self, address, register, value):
        self.registers[address, register] = value
        self.writes.append((address, register, value))

    def read_byte_data(self, address, register):
        return self.registers.get((address, register), 0)

    def write_i2c_block_data(self, address, register, values):
        for offset, value in enumerate(values):
            self.write_byte_data(address, register + offset, value)


def channel_address(logical):
    if type(logical) is not int or not 0 <= logical < 32:
        raise ValueError('Canal lógico fuera de 0–31')
    return (0x41, logical) if logical < 16 else (0x40, logical - 16)


class PCA9685:
    def __init__(self, bus):
        self.bus = bus
        self.ready = False

    def prepare(self):
        # Debe invocarse solo con LOAD físicamente apagado. Primero todos FULL_OFF.
        for address in (0x40, 0x41):
            self.bus.write_byte_data(address, 0xFD, 0x10)
            for channel in range(16):
                # Escritura individual: todavía no está habilitado auto-incremento.
                self.bus.write_byte_data(address, 0x09 + 4 * channel, 0x10)
            self.bus.write_byte_data(address, 0, 0x30)  # sleep + auto increment
            self.bus.write_byte_data(address, 0xFE, 121)  # 25 MHz / 4096 / 50 Hz
            self.bus.write_byte_data(address, 0, 0x20)
            time.sleep(.005)
            self.bus.write_byte_data(address, 0, 0xA0)
            # ALL_LED_OFF_H es escritura colectiva, no un override global:
            # no escribir 0 aquí, conservar FULL_OFF en cada canal.
        self.ready = True

    def pulse(self, logical, microseconds):
        if not self.ready:
            raise RuntimeError('PWM no preparado explícitamente')
        if not math.isfinite(microseconds) or not 500 <= microseconds <= 2500:
            raise ValueError('Pulso inválido')
        address, channel = channel_address(logical)
        ticks = round(microseconds * 4096 / 20000)
        self.bus.write_i2c_block_data(address, 6 + 4 * channel, [0, 0, ticks & 255, ticks >> 8])

    def disable(self, logical):
        address, channel = channel_address(logical)
        self.bus.write_byte_data(address, 9 + 4 * channel, 0x10)

    def disable_all(self):
        for address in (0x40, 0x41):
            self.bus.write_byte_data(address, 0xFD, 0x10)
        self.ready = False


def diagnose(bus):
    """Solo direcciones conocidas. Lecturas de registro, sin configurar PWM/IMU.

    read_byte_data envía un puntero de registro, no escribe su contenido.
    ADS7830: read_byte no selecciona canal ni proporciona un voltaje validado.
    """
    result = {}
    for address, name, register in ((0x40, 'PCA9685 A', 0), (0x41, 'PCA9685 B', 0),
                                    (0x48, 'ADS7830', None), (0x68, 'MPU6050', 0x75)):
        try:
            value = bus.read_byte(address) if register is None else bus.read_byte_data(address, register)
            result[hex(address)] = dict(name=name, responded=True, value=value,
                                       identity_verified=(value & 0x7E == 0x68) if address == 0x68 else False)
        except OSError as exc:
            result[hex(address)] = dict(name=name, responded=False, error=str(exc))
    return result


class MPU6050:
    def __init__(self, bus):
        self.bus = bus
        self.roll = self.pitch = None
        self.last = None
        self.gyro_offset = [0., 0., 0.]
        self.accel_offset = [0., 0., 0.]
        self.ready = False

    def configure(self):
        if self.bus.read_byte_data(0x68, 0x75) & 0x7E != 0x68:
            raise RuntimeError('WHO_AM_I no corresponde a MPU6050')
        for register, value in ((0x6B, 1), (0x1A, 3), (0x1B, 0), (0x1C, 0)):
            self.bus.write_byte_data(0x68, register, value)
        time.sleep(.1)
        self.last = None
        self.ready = True

    @staticmethod
    def decode(data):
        if len(data) != 14:
            raise ValueError('Bloque IMU incompleto')
        words = [int.from_bytes(bytes(data[i:i + 2]), 'big', signed=True) for i in range(0, 14, 2)]
        return [x / 16384 for x in words[:3]], [x / 131 for x in words[4:]], words[3] / 340 + 36.53

    def process(self, accel, gyro, now):
        a = [x - b for x, b in zip(accel, self.accel_offset)]
        g = [x - b for x, b in zip(gyro, self.gyro_offset)]
        if len(a) != 3 or len(g) != 3 or not all(map(math.isfinite, a + g)):
            raise ValueError('Muestra IMU inválida')
        norm = math.sqrt(sum(x*x for x in a))
        if norm < .1:
            raise ValueError('Aceleración insuficiente para estimar orientación')
        roll = math.degrees(math.atan2(a[1], a[2]))
        pitch = math.degrees(math.atan2(-a[0], math.hypot(a[1], a[2])))
        dt = now - self.last if self.last is not None else 0
        if 0 < dt < .5:
            alpha = math.exp(-dt / .5)
            self.roll = alpha * (self.roll + g[0] * dt) + (1-alpha) * roll
            self.pitch = alpha * (self.pitch + g[1] * dt) + (1-alpha) * pitch
        else:
            self.roll, self.pitch = roll, pitch
        self.last = now
        return dict(acceleration_g=a, angular_velocity_dps=g, roll=self.roll, pitch=self.pitch,
                    yaw=None, abrupt=abs(norm-1) > .5, timestamp=now)

    def read(self, now):
        if not self.ready:
            raise RuntimeError('IMU no configurada')
        a, g, temp = self.decode(self.bus.read_i2c_block_data(0x68, 0x3B, 14))
        return dict(self.process(a, g, now), temperature_c=temp)

    def calibrate(self, samples):
        if len(samples) < 50:
            raise ValueError('Se requieren 50 muestras inmóviles y niveladas')
        for axis in range(3):
            if pstdev(s[0][axis] for s in samples) > .02 or pstdev(s[1][axis] for s in samples) > .5:
                raise ValueError('Robot en movimiento')
        a = [sum(s[0][i] for s in samples)/len(samples) for i in range(3)]
        g = [sum(s[1][i] for s in samples)/len(samples) for i in range(3)]
        if abs(a[0]) > .08 or abs(a[1]) > .08 or abs(a[2]-1) > .08 or max(map(abs, g)) > 5:
            raise ValueError('Debe estar nivelado, inmóvil, eje Z arriba')
        self.accel_offset = [a[0], a[1], a[2]-1]
        self.gyro_offset = g
        self.last = None


class ADS7830:
    def __init__(self, bus, full_scale_v=None):
        self.bus, self.full_scale_v = bus, full_scale_v  # pendiente contrastar con multímetro

    def read(self, channel):
        if channel not in range(8):
            raise ValueError('Canal ADC inválido')
        command = 0x84 | (((channel << 2 | channel >> 1) & 7) << 4)
        self.bus.write_byte(0x48, command)
        values = [self.bus.read_byte(0x48) for _ in range(5)]
        raw = median(values)
        valid = 0 < raw < 255 and max(values)-min(values) <= 8
        return dict(raw=raw, valid=valid, voltage=(raw/255*self.full_scale_v)
                    if valid and self.full_scale_v is not None else None)

    def batteries(self):
        return {'input_0': self.read(0), 'input_4': self.read(4)}


class Ultrasonic:
    """Adaptador gpiozero creado solo tras verificar el nivel Echo del shield."""
    def __init__(self, sensor=None):
        self.sensor = sensor
        self.samples = deque(maxlen=5)
        self.last_valid = None
        self.failures = 0
        self._last_echo = None
        self._last_reading = None

    @classmethod
    def open(cls, *, levels_verified=False):
        if not levels_verified:
            raise RuntimeError('Verificar Echo a 3.3 V antes de solicitar GPIO')
        from gpiozero import DistanceSensor

        class EchoSensor(DistanceSensor):
            latest_echo = None

            def _read(self):
                value = super()._read()
                # La cola de gpiozero descarta None y retiene la última distancia.
                self.latest_echo = (time.monotonic(), None if value is None else value * self.max_distance * 100)
                return value

        return cls(EchoSensor(echo=22, trigger=27, max_distance=3, queue_len=1, partial=True))

    def process(self, cm, now, pan=0):
        if cm is None or not math.isfinite(cm) or not 2 <= cm < 300:
            self.failures += 1
            self.samples.clear()
            return dict(cm=None, status='NO_RESPONSE' if self.failures >= 3 else 'UNKNOWN', timestamp=now,
                        last_valid=self.last_valid, pan=pan)
        if self.samples and (now-self.samples[-1][0] > .5 or abs(pan-self.samples[-1][2]) > 3):
            self.samples.clear()
        self.failures = 0
        self.samples.append((now, cm, pan))
        self.last_valid = now
        return dict(cm=median(s[1] for s in self.samples), status='VALID', timestamp=now,
                    last_valid=now, pan=pan)

    def read(self, now, pan=0):
        if hasattr(self.sensor, 'latest_echo'):
            echo = self.sensor.latest_echo
            if echo is None or now - echo[0] > .5:
                return self.process(None, now, pan)
            if echo is not self._last_echo:
                self._last_echo = echo
                self._last_reading = self.process(echo[1], echo[0], pan)
            return dict(self._last_reading)
        try:
            # gpiozero usa espera de eco acotada; no se interpreta máximo como camino libre.
            cm = self.sensor.distance * 100
        except (AttributeError, RuntimeError, OSError):
            cm = None
        return self.process(cm, now, pan)

    def close(self):
        if self.sensor is not None:
            self.sensor.close()


class LEDs:
    def __init__(self, revision=None, spi=None, strip=None):
        self.revision, self.spi, self.strip = revision, spi, strip
        self.state = dict(rgb=[0, 0, 0], brightness=0, effect='off', hardware='SIMULATED')

    @classmethod
    def open(cls, revision):
        if revision == 2:
            from pathlib import Path
            if not Path('/dev/spidev0.0').exists():
                raise OSError('No está disponible /dev/spidev0.0 para la placa V2')
            from spidev import SpiDev
            spi = SpiDev(0, 0)
            return cls(revision, spi=spi)
        if revision == 1:
            from rpi_ws281x import PixelStrip, WS2811_STRIP_GRB
            strip = PixelStrip(7, 18, brightness=255, strip_type=WS2811_STRIP_GRB)
            strip.begin()
            return cls(revision, strip=strip)
        raise ValueError('La revisión de placa debe ser 1 o 2')

    def close(self):
        try:
            self.set([0, 0, 0], 0, 'off')
        finally:
            if self.spi is not None:
                self.spi.close()

    def set(self, rgb, brightness=.05, effect='solid'):
        if len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in rgb):
            raise ValueError('RGB inválido')
        if not math.isfinite(brightness) or not 0 <= brightness <= .2:
            raise ValueError('Brillo inicial máximo 20%')
        r, g, b = [round(v*brightness) for v in rgb]
        if self.spi is not None:
            if self.revision != 2:
                raise ValueError('SPI requiere placa de conexión V2 verificada')
            payload = [0] * 80
            for value in [g, r, b] * 7:
                payload.extend(0xF8 if value & (1 << bit) else 0x80 for bit in range(7, -1, -1))
            self.spi.xfer2(payload + [0]*80, 6400000)
        elif self.strip is not None:
            if self.revision != 1:
                raise ValueError('WS281x requiere placa V1 verificada')
            for i in range(7):
                self.strip.setPixelColorRGB(i, r, g, b)
            self.strip.show()
        self.state = dict(rgb=rgb, brightness=brightness, effect=effect,
                          hardware='REAL' if self.spi is not None or self.strip is not None else 'SIMULATED')
        return self.state
