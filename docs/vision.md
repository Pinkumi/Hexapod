# Visión local

## Detector base

La primera integración usa **YOLOv8n en ONNX Runtime CPU**, entrada 320×320, 2 hilos de inferencia, clases COCO y NMS estándar. El decoder expone caja, centro, confianza, clase y timestamp UTC. Incluye persona, mochila, botella, silla (`chair`) y mesa de comedor (`dining table`). El runtime es opcional para que la captura y el servidor sigan arrancando si falta.

ONNX Runtime publica wheels de Linux AArch64 para CPython 3.13; se declara como extra `vision`, no como dependencia base. Ultralytics ofrece YOLOv8 bajo AGPL-3.0 o Enterprise, según su documentación. HexaVision no incluye el peso en Git: [`scripts/download_model.py`](../scripts/download_model.py) lo descarga bajo petición desde el release oficial. La persona que despliegue o redistribuya el modelo debe revisar y cumplir la licencia aplicable. No se ha ejecutado una inferencia real en esta sesión porque no se pudo descargar el runtime/modelo.

Instalación y modelo explícitos:

```sh
.venv/bin/python -m pip install -e '.[vision]'
.venv/bin/python scripts/download_model.py
```

Ruta de modelo predeterminada: `models/yolov8n.onnx`; se puede cambiar con `HEXAVISION_MODEL`. No se descarga al iniciar el servidor. Pruebas de decoder usan tensores artificiales únicamente para validar geometría/filtros; no son detecciones de cámara.

## API y panel

- `GET /api/vision/status`: estado, detecciones, FPS/latencia, CPU/RAM/temperatura y antigüedad.
- `GET /api/vision/classes`: categorías COCO y configuración de perfiles.
- `POST /api/vision/start` y `/api/vision/stop`: IA separada del ciclo de cámara.
- `POST /api/vision/settings`: perfil, confianza y clases permitidas.
- `POST /api/vision/track` selecciona una detección actual por clase/centro; `POST /api/vision/track/stop` cancela el objetivo.
- `/ws/telemetry`: estado de visión para el panel y las cajas Canvas.

Si no están presentes el runtime, el modelo o la cámara, la IA no se anuncia como activa y el error se muestra en estado; MJPEG sigue siendo independiente. El buffer de captura solo mantiene el frame más reciente, por lo que inferencia lenta descarta automáticamente los anteriores.

El cuello del panel se controla mediante `SimulatedHeadTracker`: aplica un suavizado gradual, límites configurables en código y un estado explícito al perder el objetivo. Sus ángulos son objetivos simulados, no mediciones, y nunca se envían a PWM. El worker pausa la IA si lee temperatura de CPU de 85 °C o superior; la captura MJPEG continúa.
