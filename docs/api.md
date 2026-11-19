# API actual

| Ruta | Función |
|---|---|
| GET `/api/health`, `/api/robot/state` | Salud y estado del simulador con cámara/visión |
| GET `/api/camera/status` | FPS, tamaño y errores de cámara |
| POST `/api/camera/start`, `/api/camera/stop` | Iniciar/parar CSI; parar cancela IA |
| POST `/api/camera/settings` | width/height, quality 30..95, rotation 0/90/180/270; reinicio controlado y cancelación de IA |
| GET `/stream.mjpg` | Últimos JPEG compartidos, 503 si cámara no disponible |
| GET `/api/vision/status`, `/api/vision/classes` | Resultados/métricas y clases disponibles |
| POST `/api/vision/start`, `/api/vision/stop` | IA independiente; error 409 si falta cámara/modelo |
| POST `/api/vision/settings` | profile ECO/BALANCED/PERFORMANCE, confidence 0.1..0.95, lista de clases COCO |
| POST `/api/vision/track` | target_class y center {x,y}; selección reciente y movimiento simulado |
| POST `/api/vision/track/stop` | Cancelar seguimiento |
| WS `/ws/telemetry` | Estado a 1 Hz; reconexión del frontend y caducidad local de cajas |
| WS `/ws/control` | Canal previo de control simulado |

Las detecciones incluyen id temporal, clase, confianza, box {x,y,width,height}, center {x,y}, timestamp UTC. Coordenadas en píxeles fuente. `age_seconds` incluye tiempo desde captura; `frame_size` permite descartar overlays de otra resolución. El arranque de IA devuelve estado `loading`; el error de carga posterior llega por telemetría y status.

## v0.9.0rc1 — commissioning simulado

`POST /api/control/claim {token?: string}` devuelve token y lease2 s. Para renovar enviar token; para órdenes usar cabecera `X-Control-Token`. No persistir capacidades entre navegadores. Sin token válido los comandos devuelven409. STOP, desarmado y E-stop quedan accesibles como acciones de seguridad.

- `/api/robot/halt`: STOP normal, conserva postura simulada.
- `/api/robot/stop`: EMERGENCY_STOP enclavada; reset-stop autorizado desarma.
- `/api/robot/mode`: IDLE/MANUAL/GESTURE_CONTROL/AUTONOMOUS/CALIBRATION.
- `/api/calibration` GET y `/api/calibration/{name}` POST: configuración validada.
- `/api/calibration/{name}/step` POST `{delta}` máximo2°; `/disable`.
- `/api/head` POST `{pan,tilt}`; `/api/head/mode` POST `{mode:MANUAL|TRACK|SCAN}`.
- `/api/motion/settings` POST `{gait,height,step,lift,frequency}`.
- `/api/motion/posture` POST `{height,roll,pitch,yaw}`.
- `/api/greeting/preview?leg=1` GET: solo trayectoria matemática, sin ejecutar.
- `/api/simulation/sensors` POST `{enabled,distance_cm,pan,roll,pitch,battery_fault}` solo desarmado, siempre etiquetado SIMULATED.
- `/api/leds` POST `{rgb:[r,g,b],brightness:0..0.2}`: simulación.
- `/api/hardware/status` GET: disponibilidad de nodos, no escanea dispositivos.
- `/api/hardware/enable` POST: siempre423 durante esta fase.

OpenAPI es la referencia de campos y validaciones. Las rutas CSI/IA/manos/stream y /ws/telemetry se mantienen. /ws/control solo acepta STOP; las órdenes manuales usan REST con lease y caducidad600 ms. Telemetría se publica a5 Hz.
