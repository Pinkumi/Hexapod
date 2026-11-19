"""Adquisición aislada del control; instanciar solo con dispositivos ya verificados.
No abre buses ni GPIO. El runtime web mantiene sensores UNAVAILABLE o SIMULATED.
"""
from collections import deque
from copy import deepcopy
import math
import threading
import time


class BatteryMonitor:
    def __init__(self, minimum=None, maximum=None, sag_v=None):
        self.minimum, self.maximum, self.sag_v = minimum, maximum, sag_v
        self.previous = None
        self.history = deque(maxlen=120)

    def process(self, readings, now):
        values = [readings[k]['voltage'] for k in ('input_0', 'input_4')]
        configured = all(x is not None and math.isfinite(x) for x in (self.minimum, self.maximum, self.sag_v))
        valid = configured and self.minimum < self.maximum and self.sag_v > 0 and all(
            readings[k]['valid'] for k in ('input_0', 'input_4')) and all(
            v is not None and math.isfinite(v) and 0 < v <= self.maximum for v in values)
        low = valid and any(v < self.minimum for v in values)
        sag = bool(valid and self.previous and now-self.previous[0] < 2 and
                   any(old-new > self.sag_v for old, new in zip(self.previous[1], values)))
        if valid:
            self.previous = now, values
            self.history.append((now, values))
        return dict(voltages=values, valid=bool(valid), low=bool(low), sag=sag, timestamp=now,
                    percentage=None, thresholds_configured=configured)


class SensorService:
    def __init__(self, imu=None, ultrasonic=None, adc=None, battery_monitor=None, pan=lambda: 0):
        self.imu, self.ultrasonic, self.adc = imu, ultrasonic, adc
        self.battery_monitor = battery_monitor or BatteryMonitor()
        self.pan = pan
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.data = dict(source='UNAVAILABLE', imu=None, ultrasonic=None, batteries=None, errors={})

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name='hexavision-sensors')
        self._thread.start()

    def _run(self):
        count = 0
        while not self._stop.is_set():
            begin = time.monotonic()
            tasks = [('imu', self.imu, lambda: self.imu.read(time.monotonic()))]
            if count % 2 == 0:
                tasks.append(('ultrasonic', self.ultrasonic, lambda: self.ultrasonic.read(time.monotonic(), self.pan())))
            if count % 20 == 0:
                tasks.append(('batteries', self.adc, lambda: self.battery_monitor.process(self.adc.batteries(), time.monotonic())))
            for name, device, read in tasks:
                if device is None:
                    continue
                try:
                    value = read()
                    with self._lock:
                        self.data[name] = value
                        self.data['errors'].pop(name, None)
                except Exception as exc:
                    with self._lock:
                        self.data[name] = None
                        self.data['errors'][name] = str(exc)
            count += 1
            self._stop.wait(max(.001, .05-(time.monotonic()-begin)))

    def snapshot(self):
        with self._lock:
            return deepcopy(self.data)

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(2)
        if self.ultrasonic is not None and not (self._thread and self._thread.is_alive()):
            self.ultrasonic.close()
