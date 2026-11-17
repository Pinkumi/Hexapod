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
