#!/usr/bin/env python3
"""Descarga única y verificada de YOLOX Nano; nunca se llama al arrancar."""
import hashlib
from pathlib import Path
from urllib.request import urlopen

URL = 'https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx'
SHA256 = 'c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d'
DEST = Path(__file__).resolve().parents[1] / 'models/yolox_nano.onnx'

def main():
    if DEST.exists() and hashlib.sha256(DEST.read_bytes()).hexdigest() == SHA256:
        print('Modelo local verificado; no se descarga de nuevo.'); return
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(URL, timeout=60) as response:
        data = response.read(10_000_000)
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('SHA256 del modelo distinto al manifiesto; archivo local conservado')
    temporary = DEST.with_suffix('.part')
    temporary.write_bytes(data)
    temporary.replace(DEST)
    print('YOLOX Nano verificado:', DEST)

if __name__ == '__main__': main()
