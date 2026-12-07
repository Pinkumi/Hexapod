"""Salidas de articulaciones. La simulada nunca toca hardware.

La física (`PhysicalOutput`) delega en `commissioning.pca.MultiServoDriver`, que
está en el mismo módulo que el escritor del Servo Test Center y abre la misma
sesión I²C exclusiva (flock). Así solo un dueño escribe a los PCA9685 a la vez.
"""
from __future__ import annotations

from collections import deque
import math

from .config import ALL_JOINTS, LOGICAL_CHANNELS, LEG_JOINTS, MotionConfig


class SimulatedOutput:
    kind = 'SIMULACION'
    physical = False

    def __init__(self):
        self.angles: dict[str, float] = {}
        self.pulses: dict[str, float] = {}
        self.enabled: set[str] = set()
        self.writes = 0
        self.history = deque(maxlen=2000)
        self.cut = False

    def write(self, angles: dict[str, float], config: MotionConfig, now: float = 0.0):
        for name, value in angles.items():
            if name not in ALL_JOINTS or not math.isfinite(value):
                raise ValueError(f'Articulación o ángulo inválido: {name}')
            self.angles[name] = value
            self.pulses[name] = config.joints[name].pulse(value)
            self.enabled.add(name)
        self.writes += 1
        self.cut = False
        self.history.append((now, dict(angles)))

    def disable_all(self):
        self.enabled.clear()
        self.cut = True

    def close(self):
        self.disable_all()

    def status(self):
        return dict(kind=self.kind, physical=False, enabled=len(self.enabled), cut=self.cut,
                    channels={n: LOGICAL_CHANNELS[n] for n in ALL_JOINTS}, writes=self.writes)


class PhysicalOutput:
    """PWM real, solo tras activación escalonada pata por pata con confirmación.

    `session_factory` debe devolver un objeto con `.bus` y `.close()`; en el runtime
    es `commissioning.pca.HardwareSession` (flock exclusivo). Las pruebas inyectan
    buses falsos y una barrera común impide abrir I²C real.
    """
    kind = 'FISICO'
    physical = True

    def __init__(self, session_factory, driver_factory):
        self.session = session_factory()
        try:
            self.driver = driver_factory(self.session.bus)
            self.driver.assert_quiet()
        except Exception:
            self.session.close()
            raise
        self.angles: dict[str, float] = {}
        self.pulses: dict[str, float] = {}
        self.enabled: set[str] = set()
        self.writes = 0
        self.cut = True

    @property
    def bus(self):
        return self.session.bus

    def activate(self, names, angles, config: MotionConfig):
        """Primer pulso de un grupo (una pata o la cabeza). Inicializa los chips si hace falta."""
        pulses = {n: self._pulse(n, angles[n], config) for n in names}
        self.driver.activate({LOGICAL_CHANNELS[n]: p for n, p in pulses.items()})
        for name in names:
            self.angles[name], self.pulses[name] = angles[name], pulses[name]
            self.enabled.add(name)
        self.cut = False

    def write(self, angles: dict[str, float], config: MotionConfig, now: float = 0.0):
        pending = set(angles) - self.enabled
        if pending:
            raise ValueError('Articulaciones sin activar: ' + ', '.join(sorted(pending)))
        pulses = {n: self._pulse(n, v, config) for n, v in angles.items()}
        self.driver.write({LOGICAL_CHANNELS[n]: p for n, p in pulses.items()})
        self.angles.update(angles)
        self.pulses.update(pulses)
        self.writes += 1

    @staticmethod
    def _pulse(name, angle, config):
        joint = config.joints[name]
        if joint.sign is None or not joint.confirmed:
            raise ValueError(f'{name}: signo/trim sin confirmar')
        pulse = joint.pulse(angle)
        if not math.isfinite(pulse) or not joint.pulse_min_us <= pulse <= joint.pulse_max_us:
            raise ValueError(f'{name}: pulso {pulse:.0f} µs fuera de {joint.pulse_min_us:.0f}–{joint.pulse_max_us:.0f}')
        return pulse

    def legs_active(self):
        return set(LEG_JOINTS) <= self.enabled

    def disable_all(self):
        """EMERGENCIA: FULL_OFF en ambos chips. El robot se cae."""
        try:
            self.driver.disable_all()
        finally:
            self.enabled.clear()
            self.cut = True

    def emergency_cut(self):
        """Corte sin esperar al lock del driver (watchdog interno)."""
        try:
            self.driver.emergency_cut()
        finally:
            self.enabled.clear()
            self.cut = True

    def close(self):
        try:
            if self.enabled:
                self.disable_all()
        finally:
            self.session.close()

    def status(self):
        return dict(kind=self.kind, physical=True, enabled=len(self.enabled), cut=self.cut,
                    channels={n: LOGICAL_CHANNELS[n] for n in ALL_JOINTS}, writes=self.writes)
