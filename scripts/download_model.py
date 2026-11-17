#!/usr/bin/env python3
"""Descarga explícita el YOLOv8n ONNX oficial; no se ejecuta durante el arranque."""
from pathlib import Path
from urllib.request import urlretrieve

URL = "https://github.com/ultralytics/assets/releases/download/v0.0.0/yolov8n.onnx"
DEST = Path(__file__).resolve().parents[1] / "models" / "yolov8n.onnx"

def main() -> None:
    DEST.parent.mkdir(parents=True, exist_ok=True)
    temporary = DEST.with_suffix(".onnx.part")
    try:
        urlretrieve(URL, temporary)
        if temporary.stat().st_size < 1_000_000:
            raise RuntimeError("El archivo descargado es demasiado pequeño para ser el modelo esperado")
        temporary.replace(DEST)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Modelo descargado: {DEST}")
    print("Verifica su licencia y origen antes de redistribuirlo; el modelo Ultralytics se ofrece bajo AGPL-3.0 o licencia Enterprise.")

if __name__ == "__main__": main()
