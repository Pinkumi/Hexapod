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
| POST `/api/vision/settings` | profile ECO/BALANCED/PERFORMANCE/SEGUIMIENTO, confidence 0.1..0.95, lista de clases COCO |
| POST `/api/vision/track` | target_class y center {x,y}; selección reciente y movimiento simulado |
| POST `/api/vision/track/stop` | Cancelar seguimiento |
| WS `/ws/telemetry` | Estado a 1 Hz; reconexión del frontend y caducidad local de cajas |
| WS `/ws/control` | Canal previo de control simulado |

Las detecciones incluyen id temporal, clase, confianza, box {x,y,width,height}, center {x,y}, timestamp UTC. Coordenadas en píxeles fuente. `age_seconds` incluye tiempo desde captura; `frame_size` permite descartar overlays de otra resolución. El arranque de IA devuelve estado `loading`; el error de carga posterior llega por telemetría y status.

## Movimiento (rama `movimiento`)

Reemplaza las rutas del controlador simulado v0.9.0rc1 (abajo, retiradas salvo los alias indicados). Lease: `POST /api/control/claim {token?}` → cabecera `X-Control-Token`.

- GET `/api/motion/state`; WS `/ws/telemetry` publica `motion` cada 200 ms.
- POST `/api/motion/arm` (alias `/api/robot/arm`), `/disarm` (alias `/api/robot/disarm`), `/reset` (alias `/api/robot/reset-stop`).
- POST `/api/motion/stop` (alias `/api/robot/halt`) y `/api/motion/emergency` (alias `/api/robot/stop`): sin lease.
- POST `/api/motion/step {direction, hold}` (8 direcciones; con `hold` repetir cada < 500 ms), `/release`.
- POST `/api/motion/action {name, params}`: levantarse, agacharse, subir, bajar, bailar, saludar `{leg:3|4}`, girar `{degrees}`, desplazar_peso `{direction_deg}`, levantar_pata `{leg}`, recentrar.
- POST `/api/motion/settings {speed_factor, step_mm, lift_mm, turn_per_cycle_deg, body_turn}`.
- POST `/api/motion/sim/sensors` (solo simulación): CTRL/LOAD, validez, IMU, distancia libre y obstáculos por ángulo.
- POST `/api/motion/follow {action: start|stop|resume}`, `/api/motion/follow/calibrate {distance_m}`.
- GET `/api/motion/config`; POST `/api/motion/config/joint/{name}`, `/mount/{leg}`, `/battery`, `/misc`.
- POST `/api/motion/mode {mode, secured}` y `/api/motion/activate {group, supported}`: requieren además `X-Servo-Key`.

## v0.9.0rc1 — commissioning simulado (retirado)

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

## v0.9.0rc2 — Servo Test Center físico aislado

Prefijo `/api/servo-tests`. GET `/status` no abre hardware y no revela nonce ni clave. Todas las mutaciones excepto STOP/emergencia requieren `X-Servo-Key` (archivo local0600 generado por SSH), `X-Control-Token` válido y origen coincidente si el navegador envía Origin. La autorización para el primer pulso es independiente de esos permisos.

- POST `/diagnose`: lecturas dirigidas; no configura PCA ni hace PWM.
- POST `/mapping/{name}` `{changes:{...}}`: mapa físico, invalidando resultado anterior; no se edita mientras hay salida/preparación activa.
- POST `/prepare` `{servo,checklist}`: crea preparación y devuelve authorization_id privado; sin PWM.
- POST `/activate-reference` `{authorization_id,confirm_first_pulse:true}`: primera escritura de configuración y un único pulso de referencia, tras todas las barreras. No ejecutar como prueba HTTP automática sobre hardware.
- POST `/move` `{delta}`: paso individual absoluto≤2°, rechazo de cero/no finito, sin cola.
- POST `/stop` o `/emergency`: cancela futuros pasos, conserva señal. Emergencia queda enclavada.
- POST `/disable` `{secured:true}`: retira solo la señal seleccionada.
- POST `/result` `{verified,observed_positive,observed_negative,correct_joint,note}`: evidencia declarada por operador; exige pasos completados en ambos sentidos para verificar.
- POST `/reset` `{reviewed:true}`: solo sin salida activa/incierta, queda DISARMED.
- POST `/adc`: configuración contrastada con multímetro y umbrales, solo antes de preparar; no hay valores nominales inventados.
- GET `/results`: últimos200 eventos, requiere clave/lease; archivo local conserva historial completo.

Los STOP globales REST y /ws/control cancelan también la prueba física. Armar simulación se rechaza durante preparación, salida activa, fallo o emergencia físicos. No se conecta el PWM real al controlador de marchas existente. La vieja ruta /api/hardware/enable permanece bloqueada para habilitación general.
