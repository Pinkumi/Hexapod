# Manos, nodos y saludo

El botón **Activar manos** procesa frames del único CameraService a un máximo de 5 FPS, con una mano y dos hilos CPU. Dibuja 21 nodos y 21 conexiones normalizados sobre el vídeo. Apagar manos conserva el vídeo; apagar/reconfigurar cámara también cancela manos. Resultados caducan a 0,8 s y la telemetría sube a 5 Hz solo mientras manos está activo. Protección térmica: parada a 78 °C. No mueve actuadores.

Se usan los modelos oficiales MediaPipe Palm Detection y Hand Landmarks del paquete `hand_landmarker.task`, ejecutados con **LiteRT 2.3.0**. La wheel MediaPipe Tasks 1.2.3 se probó pero aborta con SIGILL porque fue compilada con AES ausente en esta Pi 4. Por tanto, la aplicación no importa MediaPipe Tasks. Su importación también necesitaba matplotlib y GLES. Esas dependencias de investigación no se requieren en ejecución final; OpenCV 4.10.0 y NumPy 2.2.4 se conservaron. No se instaló escritorio ni se modificaron paquetes del sistema.

Instalación reproducible: `.venv/bin/python -m pip install --no-deps ai-edge-litert==2.3.0` (NumPy ya disponible) y `.venv/bin/python scripts/download_hands.py`. El SHA256 y URL oficial están en `models/hand-manifest.json`. No descarga en cada arranque. El modelo se almacena localmente y no se guarda vídeo ni fotos.

Referencias: [Hand Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker), [código MediaPipe Apache-2.0](https://github.com/google-ai-edge/mediapipe), [LiteRT](https://pypi.org/project/ai-edge-litert/). El adaptador propio prepara anchors SSD (192), recorte orientado (224), puntos y lateralidad usando los contratos de esos modelos.

## Cuándo aparece SALUDO DETECTADO

- Cuatro dedos extendidos; el pulgar no se exige para tolerar diferentes aperturas.
- Palma orientada hacia la cámara estimada mediante normal 3D y lateralidad; el dorso y una mano muy de perfil se rechazan. Es una heurística con errores posibles, no certeza física.
- Movimiento lateral con al menos dos inversiones de dirección en tres segundos, cinco muestras y duración mínima de 0,7 s.
- Umbral de desplazamiento proporcional al ancho de palma; pérdida de mano, cambio de lateralidad, salto brusco o movimiento vertical grande reinician/rechazan la secuencia.
- Cooldown de cinco segundos y aviso visible durante tres segundos. Una palma quieta muestra nodos pero no es un saludo.

## API y pruebas

GET `/api/hands/status`, POST `/api/hands/start`, POST `/api/hands/stop`; estado `hands` en `/ws/telemetry`. Estado incluye puntos, palma estimada, mano abierta, FPS, latencia, error y evento `WAVE_DETECTED`.

Pruebas esenciales: tres tests temporales (oscilación, quietud/dorso y pérdida/cambio de mano). Modelo probado con muestra pública de MediaPipe: 21 puntos, mano abierta y dorso descartado; ejecución ~163 ms en primera prueba. No se presenta una prueba de saludo físico como aprobada sin observar la secuencia real completa; el usuario verifica apertura/orientación y aviso en su escena.

Prueba CSI breve: ~5 FPS manos, 75–111 ms por fotograma sin mano en la escena; WebSocket correcto, robot DISARMED y apagar manos conservó cámara disponible. El detector quedó activo para revisión. Los nodos son blancos; conexiones verdes indican palma frontal/abierta estimada y amarillas las demás orientaciones.
