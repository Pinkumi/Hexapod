# HexaVision

Panel local FastAPI para el hexápodo. **Cámara CSI e inferencia reales; motores y seguimiento de cuello simulados.** No se activan GPIO, I²C ni PWM.

## Ejecutar en la Raspberry

```sh
cd /home/pinkupi/hexapod
.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --workers 1
```

Abrir `http://pinkupi.local:8000`, pulsar **Encender cámara** y **Activar IA**. El perfil inicial es ECO (0,7 inferencias/s) para reducir consumo; puedes seleccionar BALANCED desde el panel. Las cajas se pueden ocultar sin apagar IA; apagar IA conserva el vídeo. Los botones de objetos seleccionan el seguimiento con ángulos **simulados**. Si mDNS no funciona, consultar `hostname -I` en SSH y abrir `http://IP_ACTUAL:8000`. El navegador usa rutas relativas y funciona en Wi-Fi o hotspot sin cambios de IP en código.

Solo una instancia/worker de Uvicorn; comprobar el puerto con `ss -ltnp 'sport = :8000'`. Detener la instancia propia con Ctrl+C antes de reiniciar. No ejecutar dos servidores que compitan por CSI.

## Dependencias y modelo (una sola vez)

Entorno verificado: Raspberry Pi 4B, Debian 13 ARM64, Python 3.13.5, Picamera2 del sistema, OpenCV 4.10.0, NumPy 2.2.4. Conservar `.venv` existente con `include-system-site-packages = true`.

```sh
# Solo si faltan los paquetes de cámara del sistema:
sudo apt install --no-install-recommends python3-picamera2 python3-opencv
# Para una instalación nueva, crear el venv heredando los paquetes apt:
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -e '.[vision,test]'
.venv/bin/python scripts/download_model.py
```

YOLOX Nano se guarda localmente en `models/yolox_nano.onnx` y se comprueba mediante SHA256. Nunca se descarga durante el arranque. No requiere conexión a Internet para inferencia. La licencia y procedencia están en `models/manifest.json` y `models/YOLOX-LICENSE`.

## Verificación

```sh
.venv/bin/python -m pytest -q tests
# Con el servidor ya abierto: prueba explícita de cámara/IA, sin guardar imágenes.
.venv/bin/python scripts/benchmark_vision.py --seconds 60
```

Se verificaron detecciones reales de personas con la OV5647. En tres minutos de prueba, el vídeo promedió aproximadamente 30 FPS y BALANCED 1,5 inferencias/s con 173 ms de latencia media. Son mediciones de esta escena, no una garantía para cualquier carga o temperatura. [Resultados y límites](docs/progress.md).

## Estado y documentación

[Arquitectura](docs/architecture.md) · [Visión/modelos](docs/vision.md) · [API](docs/api.md) · [Cámara](docs/camera.md) · [Red/despliegue](docs/deployment.md) · [Seguridad](docs/safety.md).

Pendientes: manos/saludos reales, shield, autenticación del futuro control físico, locomoción y autonomía. El panel actual se limita a una LAN de confianza; no exponer a Internet. La parada de software no sustituye el interruptor físico.
