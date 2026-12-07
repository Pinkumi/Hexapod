#!/usr/bin/env python3
"""Servicio de LEDs de estado (requiere sudo: rpi_ws281x usa PWM/DMA en GPIO18).

Solo dibuja patrones de una lista fija que le envía el servidor por un socket local.
Sin mensajes durante 2 s → ámbar intermitente («servidor caído»). Al terminar apaga
los LEDs. No toca I²C ni servos.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import signal
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.leds.link import ADDRESS  # noqa: E402
from app.leds.patterns import FLASHES, PATTERNS, render  # noqa: E402

TIMEOUT_S = 2.0


class LedService:
    def __init__(self, sink, clock=time.monotonic, brightness=.08):
        self.sink, self.clock, self.brightness = sink, clock, brightness
        self.message = None
        self.received = None
        self.flash = None          # (tipo, inicio)
        self.flash_id = 0
        self.rejected = 0

    def handle(self, data):
        """Acepta solo JSON con un patrón conocido; cualquier otra cosa se descarta."""
        try:
            message = json.loads(data.decode())
            pattern = message['pattern']
            if pattern not in PATTERNS:
                raise ValueError(pattern)
            flash = message.get('flash')
            if flash is not None and flash not in FLASHES:
                raise ValueError(flash)
            clean = dict(pattern=pattern, direction=-1 if message.get('direction', 1) < 0 else 1,
                         warn=bool(message.get('warn')), flash=flash, flash_id=int(message.get('flash_id', 0)))
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            self.rejected += 1
            return False
        now = self.clock()
        if clean['flash'] and clean['flash_id'] != self.flash_id:
            self.flash_id = clean['flash_id']
            self.flash = (clean['flash'], now)
        self.message, self.received = clean, now
        return True

    def frame(self):
        now = self.clock()
        if self.message is None or now - self.received > TIMEOUT_S:
            pixels = render('sin_servidor', now)
        else:
            m = self.message
            kind, start = self.flash or (None, None)
            pixels = render(m['pattern'], now, m['direction'], m['warn'], kind, None if start is None else now - start)
        self.sink(pixels, self.brightness)
        return pixels


DEMO = [('desarmado', {}), ('inactivo', {}), ('manual', {'direction': 1}), ('manual', {'direction': -1}),
        ('accion', {}), ('saludo', {}), ('siguiendo', {}), ('pausado', {}), ('evitando', {}),
        ('inactivo', {'warn': True}), ('inactivo', {'flash': 'gesto', 'flash_id': 1}),
        ('inactivo', {'flash': 'obstaculo', 'flash_id': 2}), ('inactivo', {'flash': 'perdida', 'flash_id': 3}),
        ('bloqueado', {}), ('bateria_critica', {}), ('emergencia', {}), (None, {})]


def demo(leds, args):
    service = LedService(leds.show, brightness=args.brightness)
    try:
        for pattern, extra in DEMO:
            label = 'sin_servidor (servidor caído)' if pattern is None else pattern + (f' {extra}' if extra else '')
            print('→', label, flush=True)
            if pattern is not None:
                service.handle(json.dumps(dict(pattern=pattern, **extra)).encode())
            else:
                service.received = -1e9
            end = time.monotonic() + 4
            while time.monotonic() < end:
                if pattern is not None:
                    service.received = time.monotonic()
                service.frame()
                time.sleep(1 / args.fps)
    finally:
        leds.show([(0, 0, 0)] * 7, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', type=int, choices=(1, 2), default=1)
    parser.add_argument('--brightness', type=float, default=.08, help='0–0,2 (por defecto 8 %%)')
    parser.add_argument('--fps', type=float, default=30)
    parser.add_argument('--demo', action='store_true', help='muestra cada animación 4 s y termina (no escucha al servidor)')
    args = parser.parse_args()
    if not 0 < args.brightness <= .2:
        parser.error('--brightness debe estar entre 0 y 0,2')
    from app.robotics.drivers import LEDs
    leds = LEDs.open(args.revision)
    if args.demo:
        return demo(leds, args)
    service = LedService(leds.show, brightness=args.brightness)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(ADDRESS)
    sock.setblocking(False)
    running = [True]

    def stop(*_):
        running[0] = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while running[0]:
            begin = time.monotonic()
            while True:
                try:
                    service.handle(sock.recv(512))
                except BlockingIOError:
                    break
            service.frame()
            time.sleep(max(0, 1 / args.fps - (time.monotonic() - begin)))
    finally:
        leds.show([(0, 0, 0)] * 7, 0)
        sock.close()


if __name__ == '__main__':
    main()
