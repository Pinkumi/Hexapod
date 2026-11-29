"""Lecturas eléctricas: no medir corriente ni inferir tensión de servo desde batería."""
import re
import subprocess
import time
from copy import deepcopy
from ..robotics.drivers import ADS7830


class PowerMonitor:
    def __init__(self):
        self.data = dict(timestamp=None, throttled=None, voltage=None, minimum_v=None,
                         error='Sin diagnóstico', kernel_events=[], adc_verified=False,
                         servo_rail_v=None, servo_rail_source='Sin medida por software')
        self.adc_config = None
        self.previous = None
        self.minimum = None
        self.last_kernel = -100

    def configure_adc(self, config):
        self.adc_config = config
        self.previous = self.minimum = None

    def sample(self, bus=None):
        now = time.monotonic()
        self.data['timestamp'] = now
        self.data['error'] = None
        try:
            result = subprocess.run(['vcgencmd','get_throttled'], capture_output=True, text=True, timeout=.7, check=True)
            match = re.fullmatch(r'throttled=0x([0-9a-fA-F]+)\s*', result.stdout)
            if match is None:
                raise ValueError('Respuesta get_throttled desconocida')
            self.data['throttled'] = int(match[1],16)
            if self.data['throttled'] != 0:
                self.data['error'] = 'Throttling/undervoltage actual o registrado; revisar antes de continuar'
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.data['throttled'] = None
            self.data['error'] = str(exc)
        if now-self.last_kernel >= 5:
            self.last_kernel = now
            try:
                r = subprocess.run(['dmesg','--color=never'],capture_output=True,text=True,timeout=.7,check=True)
                self.data['kernel_events'] = [line[-300:] for line in r.stdout.splitlines()
                    if re.search(r'under.?voltage|throttl|i2c.*(error|fail|timeout)',line,re.I)][-15:]
                self.data['kernel_error'] = None
            except (OSError,subprocess.SubprocessError) as exc:
                self.data['kernel_error'] = str(exc)
        return self.read_adc(bus)

    def read_adc(self, bus=None):
        self.data['voltage'] = None
        self.data['adc_verified'] = self.adc_config is not None
        if self.adc_config is not None and bus is not None:
            try:
                values = {}
                for label, spec in self.adc_config.items():
                    reading = ADS7830(bus, spec['full_scale_v']).read(spec['channel'])
                    if not reading['valid'] or reading['voltage'] is None:
                        raise ValueError('Lectura ADC inválida/saturada')
                    value = reading['voltage']+spec['offset_v']
                    if not spec['minimum_v'] <= value <= spec['maximum_v']:
                        raise ValueError(f'{label}: voltaje fuera de rango')
                    if self.previous and self.previous[label]-value > spec['max_drop_v']:
                        raise ValueError(f'{label}: caída de tensión excesiva')
                    values[label] = value
                self.minimum = {label:min(value,(self.minimum or {}).get(label,value)) for label,value in values.items()}
                self.previous = values
                self.data['voltage'], self.data['minimum_v'] = values, dict(self.minimum)
            except (OSError,ValueError) as exc:
                self.data['error'] = str(exc)
        return deepcopy(self.data)
