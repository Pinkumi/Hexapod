"""Animaciones de los 7 LEDs en anillo. Funciones puras: (patrón, tiempo) → 7 colores RGB.

Rojo siempre significa problema. Solo existen los patrones de PATTERNS: el servicio
con privilegios rechaza cualquier otro nombre.
"""
from __future__ import annotations

import math

N = 7
OFF = (0, 0, 0)
RED, ORANGE, AMBER, YELLOW = (255, 0, 0), (255, 90, 0), (255, 150, 0), (255, 210, 0)
GREEN, BLUE, PURPLE, WHITE = (0, 255, 40), (0, 70, 255), (170, 0, 255), (255, 255, 255)


def _scale(color, k):
    k = min(1.0, max(0.0, k))
    return tuple(round(c * k) for c in color)


def _all(color):
    return [color] * N


def blink(color, hz, t, duty=.5):
    return _all(color if (t * hz) % 1 < duty else OFF)


def breathe(color, period, t, low=.08):
    k = low + (1 - low) * (1 - math.cos(2 * math.pi * t / period)) / 2
    return _all(_scale(color, k))


def comet(color, rps, t, direction=1, tail=3):
    """Cascada: una luz con estela que gira por el anillo."""
    head = (t * rps * N * direction) % N
    pixels = []
    for i in range(N):
        behind = (head - i) % N if direction >= 0 else (i - head) % N
        if behind > N - 1:                       # el LED siguiente se enciende de a poco
            pixels.append(_scale(color, behind - (N - 1)))
        else:
            pixels.append(_scale(color, 1 - behind / (tail + 1)) if behind < tail + 1 else OFF)
    return pixels


def scanner(color, period, t, width=1.2):
    """Ida y vuelta por la mitad del anillo, como un escáner."""
    phase = (t / period) % 1
    pos = (N - 1) * (2 * phase if phase < .5 else 2 - 2 * phase)
    return [_scale(color, 1 - abs(i - pos) / width) for i in range(N)]


def rainbow(t, rps=.5):
    pixels = []
    for i in range(N):
        h = (i / N + t * rps) % 1
        k = int(h * 6)
        f = h * 6 - k
        q, p = round(255 * (1 - f)), round(255 * f)
        pixels.append([(255, p, 0), (q, 255, 0), (0, 255, p), (0, q, 255), (p, 0, 255), (255, 0, q)][k % 6])
    return pixels


PATTERNS = {
    'emergencia': lambda t, d: blink(RED, 4, t),
    'bateria_critica': lambda t, d: blink(RED, 1, t),
    'bloqueado': lambda t, d: _all(RED),
    'evitando': lambda t, d: scanner(ORANGE, 1.6, t),
    'siguiendo': lambda t, d: comet(GREEN, .6, t),
    'pausado': lambda t, d: breathe(GREEN, 3, t),
    'manual': lambda t, d: comet(BLUE, .7, t, d),
    'accion': lambda t, d: comet(PURPLE, .5, t),
    'saludo': lambda t, d: rainbow(t),
    'inactivo': lambda t, d: breathe(BLUE, 4, t),
    'desarmado': lambda t, d: breathe(_scale(WHITE, .35), 5, t, low=.15),   # blanco tenue que sube y baja
    'sin_servidor': lambda t, d: blink(AMBER, .5, t),
    'apagado': lambda t, d: _all(OFF),
}
FLASHES = {'gesto': .5, 'obstaculo': .5, 'perdida': .9}


def render(pattern, t, direction=1, warn=False, flash=None, flash_age=None):
    """Colores de los 7 LEDs. `warn`: LED 7 naranja intermitente (batería en aviso)."""
    pixels = list(PATTERNS[pattern](t, 1 if direction >= 0 else -1))
    if warn and pattern not in ('emergencia', 'bateria_critica', 'bloqueado', 'sin_servidor'):
        pixels[N - 1] = ORANGE if (t * 2) % 1 < .5 else OFF
    if flash in FLASHES and flash_age is not None and 0 <= flash_age < FLASHES[flash]:
        if flash == 'gesto':
            pixels = _all(WHITE)
        elif flash == 'obstaculo':
            pixels = _all(ORANGE)
        elif flash == 'perdida':                      # dos destellos amarillos
            pixels = _all(YELLOW) if (flash_age < .25 or .45 <= flash_age < .7) else _all(OFF)
    return pixels
