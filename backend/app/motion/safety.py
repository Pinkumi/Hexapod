"""Guardas de seguridad: baterías CTRL/LOAD, inclinación y validez del ultrasónico.

Una lectura ausente, vieja o imposible nunca se interpreta como «bien»:
bloquea el inicio de movimiento.
"""
from __future__ import annotations

from collections import deque
from statistics import median
import math

from .config import BatteryParams, ObstacleParams

BATTERIES = ('ctrl', 'load')


class BatteryGuard:
    """Umbrales independientes por batería. Basta que una esté baja para bloquear."""

    def __init__(self, params: BatteryParams):
        self.params = params
        self.samples = {b: deque() for b in BATTERIES}
        self.below_since = {b: None for b in BATTERIES}
        self.latched: str | None = None      # batería que disparó el bloqueo
        self.latched_at = None
        self.last = {b: None for b in BATTERIES}
        self.motion_min_load = None
        self.last_motion_min_load = None
        self.status = {b: 'SIN_DATOS' for b in BATTERIES}
        self.usb = None  # último estado de alimentación USB-C de la Raspberry

    @property
    def ctrl_usb(self):
        return self.params.ctrl_source == 'usb'

    def _usb_fresh(self, now):
        return self.usb is not None and self.last['ctrl'] is not None and now - self.last['ctrl'] <= self.params.stale_seconds

    def available(self, battery, now):
        if battery == 'ctrl' and self.ctrl_usb:
            return self._usb_fresh(now)
        return self.filtered(battery, now) is not None

    def _update_usb(self, now, reading):
        """CTRL por USB-C: bajo voltaje de la Pi sostenido equivale a CTRL crítica."""
        if isinstance(reading, dict) and reading.get('valid'):
            self.usb, self.last['ctrl'] = dict(reading), now
        if not self._usb_fresh(now):
            self.status['ctrl'] = 'SIN_DATOS'
            self.below_since['ctrl'] = None
            return False
        if self.usb.get('undervoltage'):
            self.below_since['ctrl'] = self.below_since['ctrl'] if self.below_since['ctrl'] is not None else now
            self.status['ctrl'] = 'USB_BAJO_VOLTAJE'
            return now - self.below_since['ctrl'] >= self.params.critical_seconds
        self.below_since['ctrl'] = None
        self.status['ctrl'] = 'USB_OK'
        return False

    def update(self, now, readings):
        """readings: {'ctrl': (voltios|None, válida), 'load': ...}. Devuelve batería crítica sostenida o None."""
        p = self.params
        critical = None
        for b in BATTERIES:
            if b == 'ctrl' and self.ctrl_usb:
                if self._update_usb(now, readings.get('ctrl_usb')):
                    critical = 'ctrl'
                continue
            value, valid = readings.get(b, (None, False))
            plausible = valid and value is not None and math.isfinite(value) and p.min_plausible_v <= value <= p.max_plausible_v
            queue = self.samples[b]
            if plausible:
                queue.append((now, value))
                self.last[b] = now
            while queue and now - queue[0][0] > p.filter_seconds:
                queue.popleft()
            filtered = self.filtered(b, now)
            if filtered is None:
                self.status[b] = 'INVALIDA' if not plausible and self.last[b] is not None else 'SIN_DATOS'
                self.below_since[b] = None
                continue
            if filtered < p.critical_v:
                self.below_since[b] = self.below_since[b] if self.below_since[b] is not None else now
                self.status[b] = 'CRITICA'
                if now - self.below_since[b] >= p.critical_seconds:
                    critical = critical or b
            else:
                self.below_since[b] = None
                self.status[b] = 'BAJA' if filtered < p.warn_v else 'OK'
        if critical and not self.latched:
            # CTRL tiene prioridad en el aviso porque implica apagar la Raspberry.
            self.latched = 'ctrl' if self.below_since['ctrl'] is not None \
                and now - self.below_since['ctrl'] >= p.critical_seconds else critical
            self.latched_at = now
        return critical

    def filtered(self, battery, now):
        """Mediana del último segundo: ignora caídas breves. None si no hay lectura fresca."""
        if self.last[battery] is None or now - self.last[battery] > self.params.stale_seconds:
            return None
        values = [v for _, v in self.samples[battery]]
        return median(values) if values else None

    def valid(self, now):
        return all(self.available(b, now) for b in BATTERIES)

    def can_start(self, now):
        if self.latched:
            return False, f'Batería {self.latched.upper()} baja: rearmar con más de {self.params.rearm_v:.1f} V'
        for b in BATTERIES:
            if b == 'ctrl' and self.ctrl_usb:
                if not self._usb_fresh(now):
                    return False, 'Estado de alimentación USB-C de la Raspberry desconocido'
                if self.usb.get('undervoltage'):
                    return False, 'La Raspberry reporta bajo voltaje en USB-C'
                continue
            value = self.filtered(b, now)
            if value is None:
                return False, f'Lectura de batería {b.upper()} ausente, vieja o imposible'
            if value < self.params.critical_v:
                return False, f'Batería {b.upper()} por debajo de {self.params.critical_v:.1f} V'
        return True, None

    def try_rearm(self, now):
        if self.ctrl_usb:
            if not self._usb_fresh(now) or self.usb.get('undervoltage'):
                raise ValueError('Rearme requiere alimentación USB-C de la Raspberry sin bajo voltaje')
            values = {'load': self.filtered('load', now)}
        else:
            values = {b: self.filtered(b, now) for b in BATTERIES}
        if any(v is None or v <= self.params.rearm_v for v in values.values()):
            raise ValueError(f'Rearme requiere {" y ".join(b.upper() for b in values)} por encima de {self.params.rearm_v:.1f} V')
        self.latched = self.latched_at = None
        for b in BATTERIES:
            self.below_since[b] = None

    def motion_started(self):
        self.motion_min_load = None

    def observe_motion(self, now):
        value = self.filtered('load', now)
        raw = self.samples['load'][-1][1] if self.samples['load'] else None
        for v in (value, raw):
            if v is not None:
                self.motion_min_load = v if self.motion_min_load is None else min(self.motion_min_load, v)

    def motion_finished(self):
        if self.motion_min_load is not None:
            self.last_motion_min_load = self.motion_min_load
        self.motion_min_load = None

    def snapshot(self, now):
        p = self.params
        return {b: dict(voltage=(self.samples[b][-1][1] if self.samples[b] else None), filtered=self.filtered(b, now),
                        status=self.status[b], warn_v=p.warn_v, critical_v=p.critical_v)
                for b in BATTERIES} | dict(latched=self.latched, rearm_v=p.rearm_v, ctrl_source=p.ctrl_source,
                                          ctrl_usb=dict(self.usb) if self.usb else None,
                                          motion_min_load_v=self.motion_min_load,
                                          last_motion_min_load_v=self.last_motion_min_load)


class UltrasonicFilter:
    """Mediana de varias lecturas tomadas con la cabeza quieta en la misma dirección."""

    def __init__(self, params: ObstacleParams):
        self.params = params
        self.samples = deque(maxlen=9)
        self.direction = None
        self.invalid_since = None

    def reset(self, direction=None):
        self.samples.clear()
        self.direction = direction

    def add(self, now, cm, valid, direction):
        if self.direction is None or abs(direction - self.direction) > 2:
            self.reset(direction)
        if not valid or cm is None or not math.isfinite(cm) or not 2 <= cm < 400:
            self.samples.clear()
            self.invalid_since = self.invalid_since or now
            return
        self.invalid_since = None
        self.samples.append((now, cm))

    def reading(self, now):
        """(cm, motivo). cm None si no hay mediana fresca suficiente: nunca equivale a libre."""
        fresh = [cm for t, cm in self.samples if now - t <= self.params.reading_max_age_s * 2]
        if len(fresh) < self.params.min_samples:
            return None, 'Lecturas ultrasónicas insuficientes o inválidas'
        if now - self.samples[-1][0] > self.params.reading_max_age_s:
            return None, 'Lectura ultrasónica vieja'
        return median(fresh), None


def tilt_exceeded(imu, limit):
    if not imu or not imu.get('available'):
        return False
    return abs(imu.get('roll') or 0) > limit or abs(imu.get('pitch') or 0) > limit
