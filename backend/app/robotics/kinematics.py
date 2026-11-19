"""Geometría en mm, coordenadas cuerpo X lateral/Y frontal/Z arriba.
Longitudes de referencia Freenove; medidas del montaje pendientes de validar.
"""
from dataclasses import dataclass
import math


def smooth(t):
    return t*t*t*(10+t*(-15+6*t))


@dataclass
class Geometry:
    coxa: float = 33
    femur: float = 90
    tibia: float = 110
    mounts_deg: tuple = (54, 0, -54, -126, 180, 126)
    mounts_radius: tuple = (94, 85, 94, 94, 85, 94)
    mount_z: float = 14
    reach: float = 140


class HexapodKinematics:
    def __init__(self, geometry=None):
        self.geometry = geometry or Geometry()
        if min(self.geometry.coxa, self.geometry.femur, self.geometry.tibia) <= 0:
            raise ValueError('Longitudes deben ser positivas')

    def inverse(self, x, y, z):
        g = self.geometry
        if not all(map(math.isfinite, (x, y, z))):
            raise ValueError('Coordenada no finita')
        radius = math.hypot(x, y)-g.coxa
        distance = math.hypot(radius, z)
        if radius <= 0 or not abs(g.femur-g.tibia)+1e-6 < distance < g.femur+g.tibia-1e-6:
            raise ValueError('Pie fuera del espacio alcanzable o singular')
        knee = math.acos((distance**2-g.femur**2-g.tibia**2)/(2*g.femur*g.tibia))
        hip = math.atan2(z, radius)-math.atan2(g.tibia*math.sin(knee), g.femur+g.tibia*math.cos(knee))
        return tuple(map(math.degrees, (math.atan2(y, x), hip, knee)))

    def forward(self, yaw, hip, knee):
        g = self.geometry
        a, b, c = map(math.radians, (yaw, hip, knee))
        r = g.coxa+g.femur*math.cos(b)+g.tibia*math.cos(b+c)
        return r*math.cos(a), r*math.sin(a), g.femur*math.sin(b)+g.tibia*math.sin(b+c)

    def neutral(self, height=25):
        g = self.geometry
        return [((r+g.reach)*math.cos(math.radians(a)),
                 (r+g.reach)*math.sin(math.radians(a)), -height)
                for a, r in zip(g.mounts_deg, g.mounts_radius)]

    def solve(self, feet, roll=0, pitch=0, yaw=0):
        if len(feet) != 6:
            raise ValueError('Se requieren seis pies')
        # Rotación inversa Rz Ry Rx para mantener apoyos ante inclinación de cuerpo.
        r, p, y = map(math.radians, (-roll, -pitch, -yaw))
        result = []
        for i, (x, yy, z) in enumerate(feet):
            x, yy = math.cos(y)*x-math.sin(y)*yy, math.sin(y)*x+math.cos(y)*yy
            x, z = math.cos(p)*x+math.sin(p)*z, -math.sin(p)*x+math.cos(p)*z
            yy, z = math.cos(r)*yy-math.sin(r)*z, math.sin(r)*yy+math.cos(r)*z
            angle = math.radians(self.geometry.mounts_deg[i])
            local = (x*math.cos(angle)+yy*math.sin(angle)-self.geometry.mounts_radius[i],
                     -x*math.sin(angle)+yy*math.cos(angle), z-self.geometry.mount_z)
            result.append(self.inverse(*local))
        return result

    def servo_angles(self, feet, calibration, **attitude):
        neutral = self.solve(self.neutral())
        poses = self.solve(feet, **attitude)
        targets = {}
        for i, (pose, base) in enumerate(zip(poses, neutral), 1):
            for j, joint in enumerate(('coxa', 'femur', 'tibia')):
                name = f'leg{i}_{joint}'
                servo = calibration.servos[name]
                # Inversión real se determina en calibración, nunca se presume por lado.
                targets[name] = servo.neutral+pose[j]-base[j]
                servo.pulse(targets[name])
        return targets


class Gait:
    PHASES = {'tripod': (0, .5, 0, .5, 0, .5),
              'ripple': (0, 2/3, 1/3, 1/2, 1/6, 5/6),
              'wave': (0, 1/6, 2/6, 3/6, 4/6, 5/6)}
    DUTY = {'tripod': .6, 'ripple': .8, 'wave': 5/6}

    def __init__(self, kinematics):
        self.kinematics = kinematics

    def feet(self, phase, kind='wave', height=25, step=10, lift=5, direction=(0, 1), turn=0):
        if kind not in self.PHASES or not 0 <= step <= 30 or not 0 <= lift <= 15 or not 10 <= height <= 60:
            raise ValueError('Parámetros de marcha fuera de límites iniciales')
        duty = self.DUTY[kind]
        points = []
        for i, (x, y, z) in enumerate(self.kinematics.neutral(height)):
            t = (phase+self.PHASES[kind][i]) % 1
            if t < duty:
                advance, dz = .5-smooth(t/duty), 0
            else:
                u = (t-duty)/(1-duty)
                advance, dz = -.5+smooth(u), lift*math.sin(math.pi*u)**2
            # Tangente de giro escalada con el radio del apoyo.
            vx, vy = direction[0]-turn*y/250, direction[1]+turn*x/250
            points.append((x+advance*step*vx, y+advance*step*vy, z+dz))
        self.kinematics.solve(points)  # rechazar trayectorias inalcanzables
        return points
