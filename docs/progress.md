# Progreso — 17 noviembre 2026

## Integrado y comprobado

- Conservada la única captura CSI Picamera2 existente. OV5647 detectada y probada fuera del sandbox que ocultaba los dispositivos en sesiones anteriores.
- YOLOX Nano oficial descargado, SHA256 registrado, licencia conservada; ONNX Runtime 1.32.0 y psutil 7.2.2 instalados en `.venv` sin sustituir NumPy 2.2.4/OpenCV 4.10.0.
- Detecciones reales en imagen oficial de ejemplo y en OV5647. API, WebSocket, controles de IA y overlay Canvas integrados en el mismo dashboard.
- Seguimiento con IDs temporales, límites, zona muerta y retorno neutral; actuadores exclusivamente simulados.
- Diez pruebas automatizadas pasaron: decoder, asociación temporal, validación, fallos de modelo/cámara, cancelación de inferencia, API, assets y WebSocket. El chequeo HTTP real incluye streaming MJPEG; no se ha inspeccionado visualmente un navegador de la laptop desde esta sesión.

## Medición real

60 s por perfil, vídeo CSI 640×480, YOLOX Nano fijo 416×416, CPU dos hilos; servidor HTTP activo y un espectador MJPEG durante la prueba. CPU es uso total del sistema; RAM es RSS del proceso. Promedios de muestras a 1 Hz, no percentiles ni garantías.

| Perfil | FPS vídeo media | FPS IA media | Latencia media/máxima ms | CPU media | RSS media MB | Temperatura máxima °C |
|---|---:|---:|---:|---:|---:|---:|
| ECO | 30,05 | 0,70 | 172,83 / 246,9 | 17,75 % | 254,87 | 56,97 |
| BALANCED | 30,03 | 1,50 | 173,16 / 224,4 | 27,70 % | 256,03 | 60,86 |
| PERFORMANCE | 30,06 | 3,00 | 176,11 / 295,9 | 45,70 % | 256,13 | 67,19 |

Se detectaron personas en los tres perfiles. El lector MJPEG contabilizó 5.428 inicios JPEG sin errores durante la prueba. Apagar IA conservó cámara disponible. ECO es la configuración inicial por la preferencia del usuario de reducir consumo; BALANCED queda disponible desde el panel. Pico CPU durante PERFORMANCE: 98,5 %; las otras tareas del sistema pueden influir. Pendiente prueba prolongada de horas y más escenas.

## Pendientes explícitos

- Etapa 4: manos y saludo temporal real; MediaPipe tiene wheel candidata, falta integración sin sustituir OpenCV y medición de puntos clave.
- Etapas 5–7: drivers verificados del shield, calibración, geometría real, cinemática/marchas, radar y autonomía.
- Etapa 8: joystick y visualización de locomoción/radar, eventos y control de LEDs.
- Etapa 9: autorización individual antes de cada movimiento físico.
- Etapa 10: servicio systemd preparado pero no instalado/habilitado; autenticación antes de exponer comandos físicos, watchdog completo y verificación de seguridad prolongada.

No se ha enviado PWM ni modificado GPIO, alimentación o perfiles Wi-Fi. La prueba inicial de HTTP fallida se debía a aislamiento de red; la nueva verificación usa la sesión del host autorizada. El repositorio Git se reparó desde blobs con hash idéntico y copia previa en `/tmp/hexavision-git-backup-1794955945327681009`. Commits por sección locales; a petición del usuario se dejan locales y no se reintentan push.

## Comprobación final breve

Dashboard y JavaScript HTTP 200, JPEG MJPEG real decodificado 640×480, WebSocket DISARMED/ECO, personas detectadas con ID temporal y selección de seguimiento simulado. Apagar/encender IA mantuvo cámara disponible. Se dejó servidor en puerto 8000 con cámara e IA ECO activas para revisión del usuario. Sin autostart habilitado.

## Manos y saludo — continuación

Integrados modelos oficiales MediaPipe con LiteRT (Tasks 1.2.3 falla por requisito AES). Canvas separado de 21 nodos/conexiones y aviso temporal WAVE_DETECTED. Tres pruebas temporales pasaron. Muestra pública: nodos inferidos y dorso rechazado. CSI real: ~5 FPS, 75–111 ms sin mano en la escena; WebSocket y apagado independiente comprobados. Saludo físico completo pendiente de revisión visual del usuario. Véase `docs/hands.md`.
