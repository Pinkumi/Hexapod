"""Cinemática del §3 del plan. Marco del cuerpo: X hacia la cabeza, Y izquierda, Z arriba.

Ángulos geométricos en grados. Cada servo convierte con su propio signo y trim
(`config.JointCalibration`). Un punto inalcanzable o fuera de límites rechaza la
postura completa: nunca se recortan ángulos individuales.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import JOINT_TYPES, MotionConfig


class MotionRejected(ValueError):
    """Postura o movimiento rechazado completo."""


@dataclass(frozen=True)
class Hip:
    x: float
    y: float
    angle_deg: float

    def to_leg(self, x, y, z):
        """Pie en marco del cuerpo → (r radial, t tangencial, z) desde la cadera."""
        a = math.radians(self.angle_deg)
        dx, dy = x - self.x, y - self.y
        return dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a), z

    def to_body(self, r, t, z):
        a = math.radians(self.angle_deg)
        return self.x + r * math.cos(a) - t * math.sin(a), self.y + r * math.sin(a) + t * math.cos(a), z


class Kinematics:
    def __init__(self, config: MotionConfig):
        g = config.geometry
        self.lc, self.l1, self.l2 = g.coxa_mm, g.femur_mm, g.tibia_mm
        self.femur_offset = g.femur_offset_deg
        self.hips = tuple(Hip(*h) for h in g.hips)
        self.config = config

    # --- una pata -------------------------------------------------------
    def leg_inverse(self, r, t, z, phi_tibia):
        if not all(math.isfinite(v) for v in (r, t, z, phi_tibia)):
            raise MotionRejected('Coordenada no finita')
        horizontal = math.hypot(r, t)
        l0 = horizontal - self.lc
        l3 = math.hypot(l0, z)
        if horizontal < 1e-6 or l3 < 1e-6:
            raise MotionRejected('Pie sobre el eje de la coxa')
        if not abs(self.l1 - self.l2) + 1e-6 < l3 < self.l1 + self.l2 - 1e-6:
            raise MotionRejected(f'Punto inalcanzable (distancia {l3:.1f} mm)')
        phi_t = math.degrees(math.acos((self.l1**2 + self.l2**2 - l3**2) / (2 * self.l1 * self.l2)))
        phi_f = math.degrees(math.acos((self.l1**2 + l3**2 - self.l2**2) / (2 * self.l1 * l3)))
        gamma_f = math.degrees(math.atan2(z, l0))
        coxa = 90 + math.degrees(math.atan2(t, r))
        femur = phi_f + gamma_f + self.femur_offset
        tibia = phi_t - phi_tibia + 90
        return coxa, femur, tibia

    def leg_forward(self, coxa, femur, tibia, phi_tibia):
        alpha = math.radians(femur - self.femur_offset)
        phi_t = tibia - 90 + phi_tibia
        beta = alpha + math.radians(phi_t - 180)
        l0 = self.l1 * math.cos(alpha) + self.l2 * math.cos(beta)
        z = self.l1 * math.sin(alpha) + self.l2 * math.sin(beta)
        c = math.radians(coxa - 90)
        horizontal = self.lc + l0
        return horizontal * math.cos(c), horizontal * math.sin(c), z

    # --- cuerpo ----------------------------------------------------------
    def stand_feet(self, r=None, z=None):
        m = self.config.motion
        r = m.stand_r_mm if r is None else r
        z = m.stand_z_mm if z is None else z
        return [hip.to_body(r, 0, z) for hip in self.hips]

    def phis(self):
        return [m.phi_tibia for m in self.config.mounts]

    def inverse(self, feet):
        """Seis pies (marco cuerpo) → dict articulación → ángulo geométrico, sin validar límites."""
        if len(feet) != 6:
            raise MotionRejected('Se requieren seis pies')
        angles = {}
        for i, (hip, foot, phi) in enumerate(zip(self.hips, feet, self.phis()), 1):
            try:
                values = self.leg_inverse(*hip.to_leg(*foot), phi)
            except MotionRejected as exc:
                raise MotionRejected(f'Pata {i}: {exc}') from None
            for joint, value in zip(JOINT_TYPES, values):
                angles[f'leg{i}_{joint}'] = value
        return angles

    def forward(self, angles):
        feet = []
        for i, (hip, phi) in enumerate(zip(self.hips, self.phis()), 1):
            values = [angles[f'leg{i}_{j}'] for j in JOINT_TYPES]
            feet.append(hip.to_body(*self.leg_forward(*values, phi)))
        return feet

    def solve(self, feet, limits):
        """IK + validación de límites. `limits(name)` → (mín, máx) geométricos."""
        angles = self.inverse(feet)
        violations = []
        for name, value in angles.items():
            low, high = limits(name)
            if not low - 1e-9 <= value <= high + 1e-9:
                violations.append(f'{name} {value:.1f}° fuera de {low:.0f}–{high:.0f}°')
        if violations:
            raise MotionRejected('Fuera de límites: ' + '; '.join(violations[:4]))
        return angles


def support_margin(points, center=(0.0, 0.0)):
    """Distancia con signo del centro al borde del polígono convexo de apoyo (mm)."""
    pts = sorted(set((round(p[0], 6), round(p[1], 6)) for p in points))
    if len(pts) < 3:
        return -math.inf

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        return -math.inf
    return min(cross(a, b, center) / math.dist(a, b) for a, b in zip(hull, hull[1:] + hull[:1]))
