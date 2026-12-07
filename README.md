# HexaVision v0.9.0rc2 · rama movimiento

> **Movimiento coordinado** (marcha de una pata por vez, acciones, seguimiento, gestos y obstáculos) implementado y probado **solo en simulación**. Modo físico de patas bloqueado hasta confirmar tibias, signos/trims y ADC. Ver [docs/movimiento.md](docs/movimiento.md), [PROGRESO_MOVIMIENTO.md](PROGRESO_MOVIMIENTO.md) y [PRUEBAS_FISICAS.md](PRUEBAS_FISICAS.md).

Panel local FastAPI para el hexápodo. **Cámara CSI e inferencia reales; motores y seguimiento de cuello simulados.** El arranque no activa GPIO, I²C ni PWM. Servo Test Center permite una prueba física individual con autorización explícita; marcha y gestos siguen simulados.

## Ejecutar en la Raspberry

```sh
cd /home/pinkupi/hexapod
.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --workers 1 --timeout-graceful-shutdown 5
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

Implementados: drivers con buses inyectados, calibración persistente, cinemática/marchas simuladas, control exclusivo/watchdog, gestos temporales y radar. Pendientes físicos: alimentación/shield, calibración individual, postura, marcha, sensores y evasión completa. El panel actual se limita a una LAN de confianza; no exponer a Internet. La parada de software no sustituye el interruptor físico.


## Puesta en marcha v0.9

**Comprobar las fuentes y la tensión de salida del shield antes de un primer pulso.** El usuario ahora indica baterías a CTRL/LOAD y servos sueltos conectados al shield; medición de rail y situación USB-C pendientes. No se activó ningún actuador durante desarrollo. Arranque siempre desarmado, salidas físicas bloqueadas, sin barridos ni centrado automático.

Para probar el panel sin motores: tomar control exclusivo; desarmado, inyectar un escenario de sensores explícitamente simulado; armar simulación; Servo Calibration; identificar/configurar/calibrar los canales que se van a ensayar; elegir MANUAL y mantener WASD o joystick. La marcha necesita 18 patas calibradas. Elegir GESTURE_CONTROL para probar decisiones de OK/Fist/Palma con manos y cámara activadas. STOP normal y emergencia son botones distintos.

La calibración se guarda en `config/local.calibration.json`; solo es simulada. La falta de medidas de hardware aparece como UNAVAILABLE. El arranque no reanuda escenarios ni movimiento.

[Calibración](docs/calibration.md) · [Canales](docs/servo_mapping.md) · [Cinemática](docs/kinematics.md) · [IMU](docs/imu.md) · [Ultrasonido](docs/ultrasonic.md) · [Gestos](docs/gestures.md) · [Autonomía](docs/autonomy.md).

Diagnóstico manual posterior, **solo tras auditoría y autorización**:

```sh
.venv/bin/python scripts/diagnose_i2c.py --power-verified
```

Este comando no configura PWM ni despierta IMU. No es un escaneo indiscriminado: consulta únicamente 0x40, 0x41, 0x48 y 0x68. Sin /dev/i2c-1 no realiza ninguna operación. No se ejecutó en esta entrega.


## Servo Test Center (pruebas físicas individuales)

[Procedimiento completo del primer servo](docs/servo_calibration.md) · [Resultados físicos](docs/servo_test_results.md) · [Diagnóstico eléctrico](docs/power_diagnostics.md).

El panel tiene siete grupos (patas1–6 y cabeza), mapa físico editable, checklist, autorización de referencia y pasos individuales de hasta2°. No mueve automáticamente varios servos. Solo marca VERIFICADO tras pasos positivos/negativos y confirmación visual del operador. La posición es comandada, no medida.

```sh
# Consulta sin PWM (puede indicar que falta habilitar I²C):
.venv/bin/python scripts/servo_test_diagnose.py
# Clave local para pegar solo en el panel de pruebas:
.venv/bin/python scripts/servo_test_access.py
```

Antes de usar MOVER: desarmar simulación, tomar control, diagnosticar, configurar referencia mecánica/pulso, completar comprobaciones, PREPARAR PRUEBA y autorizar explícitamente APLICAR REFERENCIA. STOP cancela trayectoria y mantiene PWM; DESHABILITAR retira solo la señal seleccionada. Un reinicio no corta por sí mismo la señal retenida en el PCA ni reanuda comandos.
