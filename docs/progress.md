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

## 19 noviembre 2026 — candidata v0.9.0rc1

Baseline `87efe16` limpio, conservado en `backup/pre-v09-20261119`. Desarrollo por commits locales, sin push por preferencia del usuario.

Implementado: protocolos PCA9685/MPU6050/ADS7830/ultrasonido/LED, servo/calibración persistente, trayectoria quíntica y límites, cinemática/FK/IK y tres marchas, posturas, cabeza manual/seguimiento/escaneo, radar y navegación conservadora, reglas de tres gestos con confirmación temporal, controlador/lease/watchdog y panel de commissioning. Levantar pata solo tiene vista previa geométrica; giro autónomo de evasión sigue bloqueado hasta validar el volumen barrido/estabilidad. El runtime conecta únicamente buses de memoria; los drivers físicos aún no se conectan al servidor.

Validación automatizada: suite de 39 pruebas pasó en 5.73 s en el host, usando hardware inyectado/falso para actuadores/sensores. Una prueba adicional de reglas geométricas OK/palma/puño pasó por separado: 40 casos distintos aprobados. Incluye mapeo, no I/O en constructor, límites, cancelación, continuidad de marcha, trayectoria sostenida/frenado, filtros/ausencia de eco, IMU/ADC/batería, fallos de sensor, lease exclusivo, caducidad, watchdog, E-stop, gestos ambiguos/pérdida/OK aislado, API y WebSockets. Compilación Python, sintaxis de ambos JavaScript con Node de VS Code y git diff --check correctos. La prueba inicial en sandbox quedó bloqueada en TestClient; se terminó y se ejecutó en host. No fue un fallo del controlador.

Servidor anterior PID1637 era Uvicorn desde terminal VS Code. SIGTERM no terminó dentro de 10 s; un SIGINT posterior permitió salida antes de iniciar sustituto. La nueva instancia tiene `--timeout-graceful-shutdown 5`, un worker, puerto8000. No se habilitó systemd.

HTTP real: /, /api/robot/state, /api/camera/status, /api/calibration, /api/hardware/status y /api/greeting/preview: 200. OpenAPI declara versión0.9.0rc1 y 41 rutas. /api/hardware/enable:423 esperado. WebSocket confirma DISARMED, armed=false, physical_outputs_locked=true.

CSI restaurada y JPEG MJPEG real de 25100 bytes decodificado a 640×480×3; no se guardó imagen. Vídeo30 FPS, manos5 FPS y última latencia73.7 ms durante comprobación breve; IA de objetos se dejó apagada como estaba. Jitter de control0.2 ms en última muestra, máximo61.97 ms durante arranque/restauración; no constituye garantía de tiempo real. Reporte local ignorado por Git: artifacts/v09-http-validation.json.

No se hizo diagnóstico I²C ni prueba de actuadores/LED/sensores físicos. El host no expone /dev/i2c-1. Alimentación actual USB-C; baterías desconectadas y usuario avisará antes de etapa física. Pendientes: mediciones/polaridad/alimentación, Echo/revisiónLED, identificación de canales/cuello, offsets reales, calibración individual, postura soportando peso, marcha y evasión real. No se declara robot físicamente funcional.

## 29 noviembre 2026 — Servo Test Center, v0.9.0rc2

Punto de recuperación local: `backup/pre-servo-tests-20261129` sobre791d490. Se conservaron captura CSI, visión, manos, REST, WebSockets y simulación. Sin push.

Auditoría: UvicornPID1595 era la única instancia Python de aplicación encontrada; no se observó servidor Freenove/pigpiod. La implementación anterior solo inyectaba MemoryBus; no hacía PWM físico. Se detectó I²C deshabilitado en /boot/firmware/config.txt y ausencia de /dev/i2c-1. No se ejecutó código oficial de movimiento, no se cambió GPIO4, /boot ni la alimentación. La consulta de permisos sudo requirió contraseña; no se intentó obtenerla ni se pidió en el chat.

Implementación: `app/commissioning/` separa mapeo/calibración físicos, driver de un canal, PowerMonitor, ServoTestManager y rutas. Clave local, comprobación de origen y lease; PREPARAR solo lee. Primer pulso requiere nonce de un solo uso con60 s, referencia definida y confirmaciones del operador. Un solo servo activo, pasos≤2°, interpolación cancelable, no cola de movimientos. STOP conserva última señal; retirar la señal exige confirmación de soporte. Un reinicio nunca reanuda órdenes. Watchdog no escribe I²C y la telemetría usa caché sin esperar un bus bloqueado. Marcha/gestos/autonomía no tienen acceso a este emisor.

El driver compara registros anteriores y rechaza PWM desconocido. Corrige la interpretación del registro colectivo ALL_LED_OFF: no libera FULL_OFF de todos los canales al preparar. El modo/prescaler del chip activo se vigilan; pruebas automáticas usan exclusivamente buses falsos y una barrera común impide abrir HardwareSession real.

Validación final: **62 pruebas Python aprobadas**. Prueba Node con DOM/fetch falsos: preparar no activa, primer pulso separado, exclusión por canal, STOP, bus ocupado y caducidad de interfaz. Comprobación de sintaxis JS y compilación Python correctas. No se hizo revisión visual completa con navegador gráfico; las pruebas de botones son de lógica/interacciones simuladas.

HTTP real: /, assets del panel, /api/servo-tests/status, /api/camera/status y /api/hardware/status:200. OpenAPI54 rutas, versión0.9.0rc2. Primera referencia sin clave:403, sin PWM. WebSocket publica DISARMED tanto en robot como en centro de pruebas;20 configuraciones,0 verificadas, output_may_hold=false. Cámara restaurada, JPEG CSI real decodificado640×480×3,30 FPS. IA/manos se conservaron apagadas como estaban. Informe local: artifacts/servo-test-http-validation.json.

Diagnóstico real de lectura: get_throttled0x0, sin eventos eléctricos encontrados en dmesg; /dev/i2c-1 no existe, por tanto ninguna dirección PCA/ADC/IMU confirmada ni voltajes leídos. ADC permanece sin calibración, lecturas null. El usuario aclaró baterías a CTRL/LOAD, servos al shield y servos sueltos. No se ha medido el rail ni confirmado situación USB-C, polaridad, referencia o primer pulso. **No se envió PWM ni se movió ningún servo.0/20 verificados físicamente.** Habilitar I²C y completar dichas verificaciones precede a cualquier prueba individual autorizada.
