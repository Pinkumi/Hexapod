# Progreso del plan de movimiento

Rama `movimiento`, creada desde `main` (3e7eb81). Commit base `349e456` con el trabajo que estaba sin guardar (decisión del usuario: «rama nueva con los cambios»). Un commit local por fase, sin push.

## Fase 0 — Revisión (sin modificar código)

**Qué existe**

- Servidor FastAPI único (`backend/app/main.py`), telemetría por `/ws/telemetry` cada 200 ms y `/ws/control` (solo STOP).
- Servo Test Center (`commissioning/`): único código que escribe PCA9685 reales (`pca.py`), con sesión I²C exclusiva por `flock` (`config/local.servo-i2c.lock`), clave local, lease y autorización por pulso. Mapa físico en `config/local.servo-mapping.json`: **20/20 canales VERIFICADO (PROVISIONAL)**, 90° = 1500 µs, 10 µs/°, límites 50–120°, ninguno invertido. Cabeza: pan 0x40/13 (lógico 29), tilt 0x40/12 (lógico 28). Coincide con la tabla del plan.
- `robotics/`: controlador de simulación sobre `MemoryBus` (modos DISARMED/IDLE/MANUAL/GESTURE_CONTROL/AUTONOMOUS…), lease de 2 s, watchdog interno, cinemática y marchas, radar, filtros de gestos, drivers MPU6050/ADS7830/ultrasónico/LED sin E/S en constructores.
- Visión: YOLOX Nano ONNX (416 px, 2 hilos), IDs temporales, seguimiento de cabeza **simulado** dentro del worker. Manos: MediaPipe palm + landmarks con LiteRT, solo se ejecutan si el botón las activa.
- Mapeo lógico 0–15 → 0x41 y 16–31 → 0x40 (`channel_address`): igual que Freenove. Ultrasónico TRIG 27 / ECHO 22 en el driver. GPIO4 no se usa en ningún sitio.
- 66 pruebas Python y la prueba Node del banco pasan antes de empezar.

**Qué falta**

Cinemática con la geometría real, marcha de una pata por vez, acciones (levantarse, saludo, baile…), estados del plan, modo físico armable y bloqueado, calibración de signos/trims/montaje de tibia, batería CTRL/LOAD con umbrales, seguimiento de persona con el cuerpo, gestos del §7, evasión de obstáculos, watchdog externo y panel de movimiento.

**Contradicciones con el plan (se conserva la opción más segura)**

1. Cinemática actual con medidas tipo Freenove (coxa 33, fémur 90, tibia 110) y marco X lateral/Y frontal → se reemplaza por la del §3.
2. La calibración simulada asigna pan/tilt a los canales 0/1; el plan y el mapa físico usan 29/28 → se usan 29/28.
3. El Servo Test Center solo confirma que cada canal se mueve en ambos sentidos; no dice el signo geométrico → los 20 signos quedan **sin calibrar** y bloquean el modo físico.
4. El plan dice que el modelo de MediaPipe incluido reconoce palma, victoria y pulgar; aquí solo está el detector de mano + 21 puntos (sin clasificador de gestos) → todos los gestos se calculan con geometría. No se agregan modelos.
5. Gestos actuales (OK = caminar, puño = STOP, palma = saludo) y umbral de inclinación 15° → se sustituyen por la tabla del §7 y 20°.
6. Marcha trípode seleccionable → queda deshabilitada.
7. ECO limita la IA a 0,7 inferencias/s por diseño (latencia medida ~173 ms); no es el límite del modelo.
8. Batería: ADS7830 entradas 0 y 4 sin saber cuál es CTRL o LOAD ni el divisor; la configuración del ADC del banco dura solo la sesión → se agrega configuración persistente que exige verificación con multímetro.
9. Pan actual 50–120° (−40/+30 respecto al frente, signo sin calibrar): la cabeza no puede mirar a los costados ni atrás.
10. Antes no existía ninguna vía para mover las patas con PWM real; ahora se agrega, bloqueada por defecto.

**Archivos que se tocarán**: nuevo paquete `backend/app/motion/` (configuración, cinemática, planificador, seguridad, gestos, seguimiento, salida, controlador, API); `robotics/` (se retiran controlador, cinemática, gestos, radar y estabilidad antiguos; se conservan drivers de sensores, `LEG_CHANNELS` y `Trajectory`); `commissioning/pca.py` (escritor multicanal en el mismo módulo y misma sesión exclusiva); `commissioning/api.py`; `vision/worker.py` y `vision/hands.py`; `main.py`; `frontend/` (página de movimiento y calibración, barra fija de STOP/EMERGENCIA, estilo); pruebas y documentación.

## Registro por fase

| Fase | Estado | Pruebas | Commit |
|---|---|---|---|
| 0 | Hecha | 66 py + 1 node (base) | 349e456 |
| 1 | Hecha | 84 py (18 nuevas) | 85e7bc4 |
| 2 | Hecha | 103 py (19 nuevas) | 7dfb385 |
| 3 | Hecha | 101 py + 2 node (se retiraron 22 pruebas del controlador antiguo) | 0524373 |
| 4 | Hecha | 108 py + 2 node | f1ef3c0 |
| 5 | Hecha | 118 py + 2 node | 935b64b |
| 6 | Hecha | 135 py + 2 node | cabda9f |
| 7 | Hecha | 141 py + 3 node | 552ebf0 + 5d74ab4 |
| 8 | Pendiente (operador) | ver PRUEBAS_FISICAS.md | — |

## Fase 1 — Cinemática y simulador

- `motion/config.py`: configuración persistente con valores seguros (signos sin calibrar, tibias sin confirmar, ADC sin verificar). Toma del Servo Test Center el pulso a 90°, µs/° y límites, **nunca el signo**. `effective_limits`: en simulación límites propuestos (coxa 65–115, fémur 80–135, tibia 35–100); en físico los actuales del banco (50–120° de servo y 1000–2000 µs) hasta aprobar los nuevos por articulación.
- `motion/kinematics.py`: IK/FK del §3 y marco X cabeza / Y izquierda / Z arriba. Rechaza la postura completa si un punto es inalcanzable o un ángulo sale de límites.
- `motion/output.py`: salida simulada (sin hardware) y clase física que solo escribe tras activación por grupo.
- Pruebas: los cuatro casos del plan (113 → 90/90/90 y 90/104/67; recomendado → tibia 69,2°; actual → 26°), ida y vuelta FK/IK, marco izquierda/derecha, inalcanzables, rechazo sin recorte, mapeo de canales, límites físicos y persistencia.
- Simulación usa PHI_TIBIA = 110,8 (montaje recomendado) porque los límites propuestos corresponden a ese montaje.

## Fase 2 — Marcha y acciones en simulación

- `motion/planner.py`: marcha de **una pata por vez** (orden 6-5-4-1-2-3, inverso hacia atrás). Cada ciclo son seis segmentos: vuela una pata con arco (sube, se traslada, apoya) mientras el cuerpo avanza 1/6 con cinco apoyadas. Si el margen del centro de masa con una pata levantada baja de 30 mm, primero desplaza el cuerpo. Trípode: no existe en el código y la configuración no permite activarlo.
- Tiempo de cada segmento proporcional al recorrido articular, con perfil trapezoidal de rampas cosenoidales (velocidad y aceleración nulas en los extremos) y verificación fina: ninguna articulación supera la velocidad pedida (prueba a 50 Hz: ≤ límite + 8 % de discretización).
- Acciones: paso en 8 direcciones, giro de N grados (ciclos ≤ 5°, máx. 10°), subir/bajar (±15 mm), bailar, saludar (pata 3 o 4, coxa ±12° 2–3 veces), desplazar peso, levantar una pata, recentrar, levantarse y agacharse.
- `motion/executor.py`: STOP termina de apoyar la pata en vuelo; en el saludo planifica un aterrizaje directo validado y, si no cabe, sigue el plan solo hasta apoyar.
- Duraciones simuladas (velocidad por defecto 0,5 → 15°/s): ciclo de 20 mm ≈ 34 s; a 30°/s ≈ 14 s. Giro de 10° ≈ 68 s. Saludo ≈ 18 s. Es lento por los 30°/s y los 25 mm de altura de paso del plan.
- Con el cuerpo 15 mm más bajo, la pata levantada 25 mm deja el fémur en 136,5° (>135°): el planificador elige otra trayectoria válida con menos altura (15 mm) y lo informa; nunca recorta un ángulo.
- **Levantarse desde el piso**: depende de la altura de la cadera con el cuerpo apoyado, que no conozco (configurable, `floor_hip_height_mm`, supuesto 40 mm). Con 40 mm y montaje recomendado cabe con apoyo a 208 mm y trayectoria recta, pero el margen a los límites es de solo 1,0°. Con 25–30 mm **no cabe** (tibia > 100°). Con 50/60/80 mm cabe con 4,2/6,7/12,6° de margen. Con el montaje actual (PHI 154) no cabe ni de pie ni caminando. Hay que medir esa altura en el robot.

## Fase 3 — Estados, seguridad y panel web (simulación)

- `motion/controller.py`: **única máquina de estados** (DESARMADO, INACTIVO, MANUAL, SIGUIENDO, PAUSADO_PALMA, EVITANDO, ACCION, BLOQUEADO), ciclo de control a 50 Hz en hilo propio y watchdog independiente (>500 ms sin ciclo → emergencia y corte). Prioridad aplicada en cada ciclo: emergencia > batería > inclinación > obstáculo > STOP > manual > gestos > seguimiento. Arranca siempre DESARMADO y en SIMULACIÓN, con el robot en el piso.
- Lease exclusivo de 2 s (un cliente a la vez). Mantener una dirección exige latidos: sin señal en 500 ms → STOP. STOP y EMERGENCIA no requieren lease y funcionan con la visión y los gestos apagados.
- `motion/safety.py`: CTRL y LOAD por separado (aviso < 7,0 V; < 6,8 V durante 3 s → STOP, agacharse despacio y BLOQUEADO hasta rearmar con > 7,2 V; CTRL baja → agacharse y luego aviso de apagar la Raspberry). Mediana de 1 s para filtrar caídas breves; lectura ausente, vieja o imposible impide iniciar. Registro del mínimo de LOAD por movimiento. Inclinación > 20° con IMU disponible → STOP y bloqueo. Ultrasónico: mediana de ≥ 3 lecturas frescas con la cabeza quieta; inválida o vieja ≠ libre.
- Planificación fuera del lock del ciclo (un ciclo tarda ~0,3 s en planificarse); la marcha continua reutiliza el ciclo desde la postura neutral.
- Retirados del runtime el controlador, la API, la cinemática, el radar y la estabilidad antiguos de `robotics/` (recuperables desde 349e456). Se conservan los drivers de sensores, `LEG_CHANNELS` y `Trajectory`. Se eliminó la clase `PCA9685` sobre `MemoryBus`: el único escritor PCA9685 es `commissioning/pca.py`.
- API `/api/motion/*` (con alias `/api/robot/arm|disarm|halt|stop|reset-stop`). Telemetría: `/ws/telemetry` ahora publica `motion`.
- Web: página **Movimiento** (sustituye a «Simulador»): sesión, modo, D-pad de 8 direcciones (toque = un paso, mantener = continuo), giro con grados, subir/bajar, acciones, telemetría (CTRL/LOAD, mínimo de LOAD, distancia, inclinación, FPS, antigüedad, gesto), vista de patas con avisos de límite y sensores simulados. Barra fija de STOP/EMERGENCIA en todas las páginas. Panel general reorganizado (cámara a la izquierda ocupando la altura; banner recortado a la derecha arriba) y estilo cómic más llamativo.
- Pruebas: desconexión (500 ms), lease caducado, dos clientes, batería baja (aviso, caída breve filtrada, crítica sostenida, agacharse, rearme), CTRL baja, mínimo de LOAD, lecturas inválidas, ultrasónico inválido/obstáculo, inclinación, IMU ausente, emergencia, STOP a mitad de paso, API y WebSocket. Node: toque/mantener/soltar/STOP sin lease.
- Nota: el servidor en marcha (PID 1368) sigue con el backend anterior; el navegador ya recibe el frontend nuevo desde disco, así que la página Movimiento no funcionará hasta reiniciar el servicio (ver informe final). No lo reinicié.

## Fase 4 — Calibración y preparación física (solo software)

- `commissioning/pca.py` sigue siendo el **único módulo que escribe PCA9685**: se agregó `MultiServoDriver` junto al `SingleServoDriver` del banco, con la misma inspección de registros. Ambos funcionan sobre `HardwareSession`, cuyo flock (`config/local.servo-i2c.lock`) impide dos dueños del bus. Además: el banco no prepara mientras el movimiento esté armado, en emergencia o en modo físico, y el movimiento no arma ni pasa a físico si el banco tiene un canal activo.
- Un chip solo se inicializa si todos sus canales están en FULL_OFF (no sobrescribe PWM desconocido). Solo se reescriben canales que cambian. EMERGENCIA: FULL_OFF colectivo en 0x40 y 0x41.
- Modo físico: requiere clave local del banco + lease + robot desarmado + **sin bloqueos**: seis tibias confirmadas con PHI ≤ 125°, 20 articulaciones con signo y trim confirmados y ADC CTRL/LOAD verificado con multímetro. Cambiar de modo no envía pulsos. Después, **primer pulso escalonado** por grupo (pata 1…6 y cabeza) con confirmación de soporte; armar exige los 20 activos. El modo físico no se guarda: tras reiniciar vuelve a SIMULACIÓN.
- En físico rigen los límites actuales del banco (50–120° de servo, 1000–2000 µs) convertidos con signo/trim, hasta que se aprueben los nuevos por articulación desde la web.
- Página **Calibración**: estado de bloqueos, signos, trims, µs/°, µs a 90°, límites nuevos y su aprobación, confirmación por articulación, montaje de cada tibia, ADC CTRL/LOAD con umbrales, altura de cadera en el piso, Echo a 3,3 V e IMU calibrada. Cambiar signo/trim/µs exige reconfirmar; cambiar límites anula la aprobación. Solo se edita en SIMULACIÓN, desarmado y quieto.
- **Watchdog**: interno (ciclo > 500 ms → emergencia y corte sin esperar al lock) y externo opcional `scripts/motion_watchdog.py` con latido en `config/local.motion-heartbeat.json`; unidad `deploy/hexavision-watchdog.service` **no instalada**.
- Qué ocurre si falla: *visión* → el seguimiento se detiene (fase 5), la marcha manual sigue; *web* → sin latido 500 ms STOP, lease 2 s STOP; *controlador bloqueado* → watchdog interno corta servos; *proceso muerto* → el PCA conserva el último pulso: el robot queda en postura con servos alimentados; el watchdog externo (si se instala) corta PWM y el robot cae; sin él, cortar LOAD.
- Pruebas con buses falsos: chips silenciosos/PWM desconocido, activación, escritura solo de cambios, signo/trim/límite de pulso, bloqueo hasta calibrar, activación escalonada y levantarse en físico simulado, emergencia y corte, batería con ADC verificado, latido y watchdog externo, API de calibración y modo físico (403 sin clave, 409 con bloqueos). Una barrera común impide abrir `HardwareSession` real en todas las pruebas.

## Fase 5 — Visión: medición, optimización y seguimiento (simulación)

**Medición por etapas** (`scripts/profile_vision.py`, cámara CSI real OV5647 640×480, Pi 4, sin ventilador; artifacts/vision-profile.json):

| Etapa | Resultado |
|---|---|
| Captura | 30 FPS (33 ms por fotograma, bloqueante) |
| Codificación JPEG q75 | ~3 ms mediana, ~8 KB/fotograma (≈1,9 Mbit/s a 30 FPS) |
| YOLOX Nano 416, 2 / 3 / 4 hilos | 157 / 140 / 138 ms → máx. 6,3 / 7,2 / 7,3 FPS aislado |
| Manos (palma + puntos), 2 hilos | 70 ms sin mano en escena |
| Combinado solo personas, 2 hilos | 6,4 FPS, CPU 61 % |
| Combinado personas + manos, 2+2 hilos | 5,2 / 5,1 FPS, CPU 82 % |
| Personas + manos con 3–4 hilos | 4,8 y 3,9 FPS (peor: contención) |

**Antes** (perfil ECO por defecto): 0,7 inferencias/s por tope de configuración; por el camino real del servidor con manos, 4,86 FPS de media (mín. 4,56).
**Después**: perfil SEGUIMIENTO sin tope (2 hilos YOLOX), manos con 1 hilo y JPEG solo cuando alguien mira el vídeo. Camino real (`scripts/follow_sim_camera.py`): **con manos 5,05 FPS de media (mín. 4,67) y manos 5,0 FPS; sin manos 6,21 FPS (mín. 6,0)**; antigüedad de la detección ≈ 220–370 ms. Con el vídeo abierto en el navegador se vuelve a codificar JPEG y baja unas décimas.
- El objetivo de 5 FPS con manos activas se cumple en promedio pero **con muy poco margen** (mínimos de 4,6–4,7). No relajé el límite: el seguimiento se detiene y no inicia con < 4 FPS sostenidos (ventana de 3 s) o detección > 700 ms.
- **Temperatura**: con carga sostenida subió de 61 °C a 76 °C en ~2 minutos. El worker existente limita la IA a 0,7 FPS desde 75 °C, lo que detendría el seguimiento. Opciones: disipador/ventilador; modelo int8 (requiere instalar `onnx` solo para convertir; no lo agregué); bajar FPS del vídeo durante el seguimiento; manos a menor tasa fuera de SIGUIENDO/PAUSADO.
- `motion/follow.py`: fija la persona seleccionada o la más centrada por ID temporal; no cambia de persona; identidad dudosa (superposición) → INACTIVO. Cabeza apunta por rumbo (en simulación se mide desde el frente porque la cámara real no gira). El cuerpo se traslada hacia el pan sin girar; girar el cuerpo es opcional (apagado). Parada a 1 m por imagen (altura; si la persona sale recortada, por ancho con un supuesto pequeño de 400 mm) o ultrasónico alineado. Llegar, perder 1 s, quedarse sin salida o visión lenta → INACTIVO; volver exige el botón. En físico exige distancia calibrada.
- Hallazgo: con 640×480 y focal ~634 px una persona entera de 1,7 m no cabe en la imagen a menos de ~2,2 m; en la práctica la parada a 1 m dependerá del ultrasónico o de la estimación por ancho.
- Corrida con cámara real: **no había ninguna persona frente a la cámara**, así que el seguimiento con una persona real queda pendiente (lo prueban las pruebas automáticas con detecciones sintéticas).
- Web: tarjeta «Seguir persona» (seguir, dejar, reanudar, girar cuerpo, distancias, calibración). El botón cambia la IA a SEGUIMIENTO si hace falta.

## Fase 6 — Gestos (simulación)

- `motion/gestures.py`: clasificación geométrica sobre los 21 puntos (no hay clasificador de MediaPipe incluido): ✋ palma, 👌 OK, ✌️ victoria, 👉/👈 índice horizontal, 👇/☝️ índice vertical. Confianza mínima 0,8.
- Filtro: ✋ 300 ms, el resto 600 ms, con ≥ 2 fotogramas nuevos (el mismo fotograma no cuenta dos veces). Se ejecuta una vez; para otro gesto hay que retirar la mano 1,5 s.
- Acciones según estado: ✋ siguiendo → PAUSADO_PALMA; 👌 en pausa con la persona visible → reanuda; ✌️ siguiendo/pausa/inactivo → detener, saludar, INACTIVO; 👉/👈 en INACTIVO → un paso lateral (zona no vista: paso corto); 👇/☝️ en INACTIVO → bajar/subir 5 mm. Siguiendo o en pausa solo cuentan las manos de la persona fijada (muñeca y centro dentro de su caja); mano sin asociar → solo ✋. Los gestos exigen robot armado y un cliente web con lease vigente. La planificación de un gesto corre en segundo plano para no frenar el ciclo de 50 Hz.
- **Espejo**: la imagen no está en espejo (Picamera2 sin volteo, rotación 0, el panel no voltea). Un dedo hacia la derecha de la imagen mueve al robot a su derecha; si la persona, de frente, apunta a su derecha, el robot va a su izquierda, como pide el plan. Nota: la etiqueta Left/Right de MediaPipe supone imagen en espejo; no se usa para la dirección.
- Botón de manos existente: apagado = el hilo de manos no corre (sin cálculo); el motor de gestos queda inactivo.
- Web: etiqueta del gesto sobre la mano en el vídeo, progreso de confirmación y resultado en Movimiento y en la telemetría.
- Pruebas con puntos sintéticos para cada gesto, baja confianza, dirección sin espejo, filtro temporal y rearme, asociación de manos y acciones en el controlador. Los gestos con manos reales **no** se probaron (no había nadie frente a la cámara).

## Fase 7 — Obstáculos y cierre

- `motion/avoidance.py`: antes de avanzar hacia una dirección visible apunta la cabeza, espera 0,4 s y exige mediana válida y fresca (si no llega en 3 s, STOP). A < 35 cm: STOP (apoyando la pata), mira a la derecha y a la izquierda dentro del pan (−40°/+30°, en diagonal) y mide. Manual: muestra direcciones libres y espera la orden (no se mueve solo). Siguiendo: hasta 2 pasos laterales (zona no vista: 10 mm) hacia el lado más libre y vuelve a medir; sin salida → INACTIVO. Siguiendo, si el ultrasónico alineado marca < 35 cm pero la imagen sitúa a la persona lejos, se trata como obstáculo; entre 35 cm y 1 m se detiene (cualquier medida < 1 m detiene, como pide el plan).
- Web: indicador de obstáculos en la telemetría (exploración, lados libres, pasos laterales) y flechas «no vista».
- Regresión completa: 141 pruebas Python, 3 pruebas Node (panel de movimiento, banco de servos, existencia de todos los `#id` usados por los scripts), sintaxis JS, compilación Python y `git diff --check` correctos. No hay navegador gráfico en la Pi: el panel no se revisó visualmente.
- Documentación: `docs/movimiento.md` (uso, configuración, límites, fallos), `docs/kinematics.md`, `docs/gestures.md`, `docs/autonomy.md`, `docs/api.md` y README actualizados.
- Corrección de seguridad posterior: el primer pulso de cada grupo comanda **90° de servo (1500 µs)**, la última referencia usada en el banco, en lugar de la postura de piso (fémur ~132°, tibia ~95°). Tras activar todo, la postura queda INTERMEDIA: sobre el soporte «Agacharse» lleva las patas a la postura de piso por una trayectoria validada; en el piso, «Levantarse».
- Con los límites actuales del banco (50–120° de servo) y fémur de signo +1, levantarse desde el piso **no cabe** (fémur ~132°): hay que aprobar los límites nuevos del fémur y la tibia. Con signo −1 sí cabe (margen 0,9° con cadera a 40 mm). Caminar de pie cabe en todos los casos.

## Informe final (§10)

### Implementado
Máquina de estados única a 50 Hz con watchdog; cinemática del §3; marcha de una pata por vez en 8 direcciones, giro, subir/bajar, bailar, saludar, desplazar peso, levantar pata, levantarse y agacharse; STOP con apoyo y EMERGENCIA con corte; lease exclusivo, latidos de 500 ms; batería CTRL/LOAD con umbrales; inclinación; ultrasónico con mediana; obstáculos con exploración; seguimiento de persona; siete gestos; modo físico bloqueado con activación escalonada; calibración web; watchdog externo opcional; páginas Movimiento y Calibración, barra fija STOP/EMERGENCIA y nuevo estilo cómic.

### Resultado real de las pruebas
141 pruebas Python y 3 Node aprobadas (todas con buses y sensores simulados; una barrera impide abrir I²C real). Mediciones de visión con la cámara CSI real. **Ninguna prueba física**: no se envió PWM ni se movió ningún servo.

### FPS antes y después (Pi 4, cámara real)
| | Antes | Después |
|---|---|---|
| Perfil por defecto (ECO) | 0,7 inferencias/s (tope) | sin cambio (ECO sigue por defecto) |
| Personas + manos, camino del servidor | 4,86 FPS media (mín. 4,56) | 5,05 FPS media (mín. 4,67), manos 5,0 |
| Solo personas | ~6,4 FPS (perfilado) | 6,21 FPS media (mín. 6,0) |

### Solo simulado
Toda la marcha, las acciones, el seguimiento, los gestos, la evasión y la cabeza. La salida física (MultiServoDriver, PhysicalOutput, PhysicalSensors) solo se ejercitó con buses falsos.

### No pude hacer
Pruebas físicas (son tuyas); seguimiento y gestos con una persona y manos reales (no había nadie frente a la cámara); revisión visual del panel (no hay navegador gráfico en la Pi); modelo int8 (requiere instalar `onnx`); corrección del giro con el giroscopio (no se estima yaw); confirmar la altura de la cadera en el piso, la FOV real de la cámara y el centro de masa.

### Contradicciones encontradas
Las 10 de la fase 0, más: el primer pulso a postura de piso implicaba un salto grande (ahora 90° de servo); con límites actuales y fémur +1 no cabe levantarse; con 640×480 una persona entera no cabe a < 2,2 m (la parada a 1 m depende del ultrasónico/ancho); la temperatura alcanza 75 °C con carga sostenida y el worker reduce la IA, lo que detiene el seguimiento; el checklist del banco pide 4,8–6,0 V en la salida del servo, mientras el plan describe LOAD a 7–8,4 V (el banco no se modificó).

### Cómo iniciar
El servidor actual (PID 1368) corre en una terminal con el código anterior; el navegador ya recibe el frontend nuevo, así que la página Movimiento no funcionará hasta reiniciar. En esa terminal: Ctrl+C y luego
`cd /home/pinkupi/hexapod && .venv/bin/python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 --workers 1 --timeout-graceful-shutdown 5`.
**El reinicio no mueve servos**: el arranque no abre I²C ni escribe PWM, arranca DESARMADO y en SIMULACIÓN; el cierre no corta ni cambia señales. Hoy el banco informa `output_may_hold = false`. Si algún canal tuviera señal retenida, seguiría igual, sin moverse.

### Cómo volver a la versión anterior
`git switch main` vuelve al último commit de main (3e7eb81), **sin** tu trabajo que estaba sin guardar; ese trabajo está en el commit base 349e456 de esta rama. Para el estado exacto previo al plan: `git switch -c antes-del-plan 349e456`. Para olvidar la configuración de movimiento: borrar `config/local.motion.json` (ignorado por Git). Reinicia el servidor después de cambiar de rama.

## Ajuste posterior — Raspberry por USB-C

El usuario alimenta la Raspberry por USB-C con la batería CTRL desconectada. Nueva opción `battery.ctrl_source = 'usb'` (Calibración → Baterías): CTRL se vigila con el bit de bajo voltaje actual de `vcgencmd get_throttled` (1 Hz); bajo voltaje sostenido 3 s se trata como CTRL crítica (agacharse, bloquear, avisar de apagar la Pi). LOAD sigue obligatoria con sus umbrales, y el modo físico solo exige LOAD verificada. La medición de CTRL por ADC sigue disponible (`ctrl_source = 'adc'`). `scripts/check_peripherals.py adc` lee el ADS7830 en solo lectura para identificar LOAD y su fondo de escala.
