"""Canales de patas y trayectoria quíntica usada por el Servo Test Center."""
import math

LEG_CHANNELS = ((15, 14, 13), (12, 11, 10), (9, 8, 31), (22, 23, 27), (19, 20, 21), (16, 17, 18))


class Trajectory:
    """Quíntica con velocidad y aceleración nulas en extremos; cancelación por descarte."""
    def __init__(self, servo, start, end, now):
        servo.pulse(start)
        servo.pulse(end)
        distance = abs(end-start)
        self.duration = max(.1, 1.875*distance/servo.max_velocity,
                            math.sqrt(5.774*distance/servo.max_acceleration))
        self.start, self.end, self.time = start, end, now

    def at(self, now):
        t = min(1., max(0., (now-self.time)/self.duration))
        u = t*t*t*(10+t*(-15+6*t))
        return self.start+(self.end-self.start)*u, t >= 1
