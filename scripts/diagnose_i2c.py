#!/usr/bin/env python3
"""Sin escaneo general ni inicialización de actuadores. Ejecutar manualmente."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'backend'))
from app.robotics.drivers import diagnose


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--power-verified', action='store_true', help='Auditoría eléctrica completada por operador')
    args = parser.parse_args()
    if not args.power_verified:
        parser.error('No abrir I²C sin --power-verified tras verificar la alimentación')
    if not Path('/dev/i2c-1').exists():
        parser.exit(2, '/dev/i2c-1 no disponible; no se modificó configuración de arranque\n')
    from smbus2 import SMBus
    with SMBus(1) as bus:
        print(json.dumps(diagnose(bus), indent=2))


if __name__ == '__main__':
    main()
