"""Radar sectorial, nunca un mapa 3D ni distancia por objeto visual."""
import math


class AutonomousNavigation:
    def __init__(self, stop_cm=35, slow_cm=65):
        if not 0 < stop_cm < slow_cm:
            raise ValueError('Umbrales inválidos')
        self.stop_cm, self.slow_cm = stop_cm, slow_cm
        self.sectors = {}
        self.state = 'STOPPED'
        self.suggested = None

    def observe(self, sample, now):
        if not sample or sample.get('status') != 'VALID' or sample.get('cm') is None:
            return
        if not math.isfinite(sample['cm']) or not 0 <= now-sample['timestamp'] < .5:
            return
        self.sectors[round(sample['pan']/15)*15] = dict(sample)

    def decide(self, now, stable):
        self.suggested = None
        self.sectors = {a: s for a, s in self.sectors.items() if now-s['timestamp'] < 3}
        front = self.sectors.get(0)
        if not stable:
            self.state = 'UNSTABLE'
            return 'stop', 0
        if not front or now-front['timestamp'] > .5:
            self.state = 'UNKNOWN_FRONT'
            return 'stop', 0
        if front['cm'] <= self.stop_cm:
            self.state = 'SCAN_REQUIRED'
            clear = [a for a, s in self.sectors.items() if abs(a) >= 30 and s['cm'] > self.slow_cm]
            self.suggested = max(clear, key=lambda a: self.sectors[a]['cm']) if clear else None
            # El haz frontal no valida el volumen barrido por seis patas al girar.
            # Se sugiere dirección; un giro requiere validación de espacio completa.
            return 'stop', 0
        self.state = 'ADVANCING'
        return 'forward', .08 if front['cm'] < self.slow_cm else .15

    def status(self):
        return dict(state=self.state, sectors=list(self.sectors.values()), suggested=self.suggested,
                    stop_cm=self.stop_cm, slow_cm=self.slow_cm, map_type='2D_SECTORS')
