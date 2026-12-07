"""Enlace del servidor (sin privilegios) con el servicio de LEDs por un socket local de datagramas.

Elige un patrón según el estado, con la misma prioridad que la seguridad, y lo envía a
10 Hz. Si el servicio no está corriendo, los envíos fallan en silencio: los LEDs nunca
afectan al movimiento.
"""
from __future__ import annotations

import json
import socket

ADDRESS = '\0hexavision-leds'   # socket abstracto de Linux: sin archivo ni permisos que gestionar


def choose(robot):
    """(patrón, dirección, aviso_batería) según el estado del controlador."""
    State = robot.State
    battery = robot.battery
    status = battery.status
    warn = status.get('load') in ('BAJA', 'CRITICA') or status.get('ctrl') in ('BAJA', 'CRITICA', 'USB_BAJO_VOLTAJE')
    direction = 1
    if robot.emergency:
        return 'emergencia', direction, warn
    if battery.latched:
        return 'bateria_critica', direction, warn
    if robot.state == State.BLOQUEADO:
        return 'bloqueado', direction, warn
    if robot.state == State.EVITANDO:
        return 'evitando', direction, warn
    if robot.state == State.SIGUIENDO:
        return 'siguiendo', direction, warn
    if robot.state == State.PAUSADO_PALMA:
        return 'pausado', direction, warn
    if robot.state == State.MANUAL:
        angle = (robot.manual or {}).get('angle', 0)
        return 'manual', -1 if angle < 0 or abs(angle) > 90 else 1, warn   # derecha/atrás: sentido horario
    if robot.state == State.ACCION:
        name = (robot.current or {}).get('name', '').lower()
        return ('saludo' if 'salud' in name else 'accion'), direction, warn
    if robot.state == State.INACTIVO:
        return 'inactivo', direction, warn
    return 'desarmado', direction, warn


class LedLink:
    def __init__(self, address=ADDRESS, period=.1, sender=None):
        self.address, self.period = address, period
        self.sock = None
        self.sender = sender
        self.last_sent = -1e9
        self.sequence = 0
        self.flash = None
        self.flash_id = 0
        self._gesture_time = None
        self._avoid_phase = None
        self._follow_reason = None
        self.last_message = None

    def _events(self, robot, now):
        last = robot.gestures.last if robot.gestures else None
        if last and last.get('time') != self._gesture_time:
            self._gesture_time = last.get('time')
            self._new_flash('gesto')
        phase = robot.avoidance.phase if robot.avoidance else None
        if phase == 'scan' and self._avoid_phase != 'scan':
            self._new_flash('obstaculo')
        self._avoid_phase = phase
        reason = robot.follow.reason if robot.follow else None
        if reason != self._follow_reason and reason and 'perdida' in reason:
            self._new_flash('perdida')
        self._follow_reason = reason

    def _new_flash(self, kind):
        self.flash_id += 1
        self.flash = (kind, self.flash_id)

    def update(self, robot, now):
        self._events(robot, now)
        if now - self.last_sent < self.period:
            return
        self.last_sent = now
        pattern, direction, warn = choose(robot)
        self.sequence += 1
        message = dict(pattern=pattern, direction=direction, warn=warn, seq=self.sequence,
                       flash=self.flash[0] if self.flash else None, flash_id=self.flash[1] if self.flash else 0)
        self.last_message = message
        self.send(json.dumps(message).encode())

    def send(self, data):
        if self.sender:
            return self.sender(data)
        try:
            if self.sock is None:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
                self.sock.setblocking(False)
            self.sock.sendto(data, self.address)
        except OSError:
            pass  # servicio de LEDs ausente: no afecta al robot

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
