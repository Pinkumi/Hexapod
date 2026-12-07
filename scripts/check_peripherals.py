#!/usr/bin/env python3
"""Pruebas locales del MPU6050, el ultrasonido y los siete LEDs."""
import argparse
import json
import math
from pathlib import Path
import signal
from statistics import median
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.robotics.drivers import LEDs, MPU6050, Ultrasonic


def check_mpu():
    from smbus2 import SMBus

    with SMBus(1) as bus:
        imu = MPU6050(bus)
        imu.configure()
        samples = []
        for _ in range(20):
            samples.append(imu.read(time.monotonic()))
            time.sleep(.05)

    gravity = median(math.hypot(*sample['acceleration_g']) for sample in samples)
    rotation = median(math.hypot(*sample['angular_velocity_dps']) for sample in samples)
    return dict(passed=.8 <= gravity <= 1.2 and rotation < 10,
                who_am_i='0x68', samples=len(samples), acceleration_norm_g=gravity,
                rotation_norm_dps=rotation, last=samples[-1])


def check_ultrasonic(reference_cm):
    ultrasonic = Ultrasonic.open(levels_verified=True)
    samples = {}
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and len(samples) < 10:
            reading = ultrasonic.read(time.monotonic())
            if reading['status'] == 'VALID':
                samples[reading['timestamp']] = reading['cm']
            time.sleep(.03)
    finally:
        ultrasonic.close()

    distance = median(samples.values()) if samples else None
    tolerance = max(3, reference_cm * .1)
    return dict(passed=len(samples) >= 5 and abs(distance - reference_cm) <= tolerance,
                samples=len(samples), cm=distance, reference_cm=reference_cm, tolerance_cm=tolerance)


def check_leds(revision):
    leds = LEDs.open(revision)
    try:
        leds.set([0, 0, 0], 0, 'off')
        for color, rgb in [('rojo', [255, 0, 0]), ('verde', [0, 255, 0]), ('azul', [0, 0, 255])]:
            print(f'Observa los siete LEDs en {color}', file=sys.stderr, flush=True)
            leds.set(rgb)
            time.sleep(2)
    finally:
        leds.close()

    observed = input('¿Los siete mostraron rojo, verde y azul en orden y luego se apagaron? [s/N] ').strip().lower()
    return dict(passed=observed in ('s', 'sí', 'si'), revision=revision)


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='device', required=True)
    modes.add_parser('mpu', help='deja el robot inmóvil durante la prueba')
    ultrasonic = modes.add_parser('ultrasonic', help='mide un objeto plano a una distancia conocida')
    ultrasonic.add_argument('--echo-3v3', action='store_true', required=True,
                            help='confirma que Echo llega a la Raspberry a 3.3 V como máximo')
    ultrasonic.add_argument('--reference-cm', type=float, required=True)
    leds = modes.add_parser('leds', help='ciclo RGB de bajo brillo con confirmación visual')
    leds.add_argument('--revision', required=True, type=int, choices=(1, 2))
    args = parser.parse_args()
    if args.device == 'ultrasonic' and not 5 <= args.reference_cm <= 250:
        ultrasonic.error('--reference-cm debe estar entre 5 y 250')
    if args.device == 'leds' and not sys.stdin.isatty():
        leds.error('la prueba visual requiere una terminal interactiva')
    signal.signal(signal.SIGTERM, interrupt)

    try:
        if args.device == 'mpu':
            result = check_mpu()
        elif args.device == 'ultrasonic':
            result = check_ultrasonic(args.reference_cm)
        else:
            result = check_leds(args.revision)
    except KeyboardInterrupt:
        return 130
    except (ImportError, OSError, EOFError, RuntimeError, ValueError) as exc:
        result = dict(passed=False, error=str(exc))

    print(json.dumps(dict(device=args.device, **result), indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
