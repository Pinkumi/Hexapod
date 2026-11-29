#!/usr/bin/env python3
"""Clave local para Servo Test Center. No accede a buses, PWM ni GPIO."""
from pathlib import Path
import os
import secrets


def main():
    path=Path(__file__).resolve().parents[1]/'config/local.servo-test-key'
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists():
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:
            f.write(secrets.token_urlsafe(32)+'\n')
    print('Pega esta clave solo en Servo Test Center (no en el chat):')
    print(path.read_text().strip())
    print('La clave no autoriza por sí sola PWM: faltan preparación y autorización explícita.')


if __name__=='__main__':
    main()
