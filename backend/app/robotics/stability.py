"""Geometría de apoyo estimada; nunca equivale a contacto o equilibrio medido."""
import math


def support_margin(feet, excluded, center=(0, 0)):
    points = sorted((p[0], p[1]) for i, p in enumerate(feet) if i != excluded)
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def half(sequence):
        hull=[]
        for p in sequence:
            while len(hull)>=2 and cross(hull[-2],hull[-1],p)<=0:
                hull.pop()
            hull.append(p)
        return hull
    hull=half(points)[:-1]+half(reversed(points))[:-1]
    if len(hull)<3:
        return -math.inf
    return min(cross(a,b,center)/math.dist(a,b) for a,b in zip(hull,hull[1:]+hull[:1]))


def greeting_preview(kinematics, leg=0, height=25):
    if leg not in (0, 5):
        raise ValueError('Selecciona una pata delantera de referencia: 1 o 6')
    base=kinematics.neutral(height)
    if support_margin(base,leg)<25:
        raise ValueError('Margen de apoyo geométrico insuficiente')
    frames=[]
    for n in range(41):
        t=n/40
        points=list(base)
        x,y,z=points[leg]
        envelope=math.sin(math.pi*t)**2
        points[leg]=(x+3*math.sin(4*math.pi*t)*envelope,y,z+8*envelope)
        kinematics.solve(points)
        frames.append(points)
    return dict(frames=frames, leg=leg+1, estimated_support_margin_mm=support_margin(base,leg),
                physical_execution_allowed=False, reason='Apoyos, centro de masa y estabilidad física sin verificar')
