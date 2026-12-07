"""Watchdog externo de la salida física de patas. NO se ejecuta automáticamente.

Lee `config/local.motion-heartbeat.json`. Si indica salida física activa, el
latido tiene más de `--stale` segundos y el proceso del servidor ya no existe,
abre la sesión I²C exclusiva (flock) y escribe FULL_OFF en 0x40 y 0x41: los
servos quedan sin señal y el robot cae. Si el proceso sigue vivo pero bloqueado,
no puede tomar el bus (lo retiene el flock): solo avisa; usa el corte físico LOAD.

Instalarlo es una decisión del operador (ver deploy/hexavision-watchdog.service).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def cut(session_factory):
    session = session_factory()
    try:
        for address in (0x40, 0x41):
            session.bus.write_byte_data(address, 0xFD, 0x10)
    finally:
        session.close()


def check(path, stale, session_factory, now=time.time, is_alive=alive, log=print):
    try:
        beat = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return 'SIN_LATIDO'
    if not beat.get('physical_active'):
        return 'INACTIVO'
    age = now() - float(beat['time'])
    if age <= stale:
        return 'OK'
    if is_alive(int(beat['pid'])):
        log(f'ALERTA: controlador PID {beat["pid"]} sin latido hace {age:.1f} s pero vivo; no se puede tomar el bus. Corta LOAD.')
        return 'BLOQUEADO_VIVO'
    try:
        cut(session_factory)
    except Exception as exc:  # sin bus no hay corte por software
        log(f'ALERTA: no se pudo cortar PWM ({exc}). Corta LOAD físicamente.')
        return 'CORTE_FALLIDO'
    Path(path).write_text(json.dumps(dict(beat, physical_active=False, cut_by_watchdog=now())))
    log(f'Controlador PID {beat["pid"]} terminado con salida física activa: FULL_OFF escrito en 0x40 y 0x41.')
    return 'CORTADO'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--heartbeat', default=str(ROOT / 'config/local.motion-heartbeat.json'))
    parser.add_argument('--stale', type=float, default=1.0)
    parser.add_argument('--period', type=float, default=.25)
    args = parser.parse_args()
    from app.commissioning.pca import HardwareSession
    factory = lambda: HardwareSession(ROOT / 'config/local.servo-i2c.lock')
    while True:
        check(args.heartbeat, args.stale, factory)
        time.sleep(args.period)


if __name__ == '__main__':
    main()
