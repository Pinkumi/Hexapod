# HexaVision: movimiento, control web, seguimiento y gestos

Trabajas en `/home/pinkupi/hexapod`, en la Raspberry Pi 4B (8 GB) del robot. El servidor FastAPI, el dashboard, los WebSockets, la detección de personas, el seguimiento con la cabeza y el Servo Test Center ya existen. Tu tarea es agregar movimiento coordinado, control manual desde la web, seguimiento de una persona y órdenes por gestos, sin romper lo que ya funciona.

## 1. Reglas de trabajo

1. **Implementa todo el software seguido, sin pedirme permiso entre fases.** Haz la fase 0 y continúa con las demás en el orden de la sección 9, todo en simulación. Ejecuta las pruebas al cerrar cada fase y no avances con pruebas fallidas. Detente solo si falta un dato que no puedas dejar configurable con un valor seguro, si una acción podría mover servos o borrar trabajo, o al llegar a las pruebas físicas, que hago yo. Lleva el avance en `PROGRESO_MOVIMIENTO.md` para poder retomar si se corta la sesión.
2. **Nunca actives servos.** No ejecutes scripts, endpoints, pruebas ni reinicios del servicio que puedan enviar PWM real. Las pruebas usan un driver simulado. Yo activo cada prueba física desde la web.
3. El modo predeterminado al arrancar es **SIMULACIÓN**. El modo físico se arma desde la web y se desarma al reiniciar.
4. Distingue siempre entre configurado, simulado y probado físicamente. No afirmes que algo funciona en el robot si yo no lo confirmé.
5. Reutiliza el código existente: un solo módulo puede escribir a los PCA9685. Servo Test Center, cabeza y marcha pasan por él, con exclusión mutua.
6. Lee solo los archivos necesarios. No reescribas el dashboard ni agregues dependencias sin explicar por qué.
7. Si el código contradice este documento, conserva la opción más segura, anótala en el progreso e inclúyela en el informe final. Pregunta solo si ninguna opción es segura.
8. Antes de editar, revisa `git status`. Si hay repositorio sin cambios pendientes, crea la rama `movimiento` y haz un commit local por fase, sin push. Si no hay repositorio o hay cambios sin guardar, avísame y espera.

## 2. Hardware

- Freenove Spider Shield (kit FNK0052) por I²C: PCA9685 en 0x40 y 0x41, ADC ADS7830 en 0x48, MPU6050 esperado en 0x68 (por confirmar).
- En el código de Freenove, los canales lógicos 0-15 usan 0x41 y los 16-31 usan 0x40 (canal menos 16). Comprueba que el proyecto haga lo mismo.
- 18 servos MG996R en patas que **no son de Freenove**. La cabeza sí es la estructura de Freenove, con cámara y ultrasónico que se mueven juntos.
- En el código de Freenove: ultrasónico TRIG=GPIO27 y ECHO=GPIO22; GPIO4 en alto corta la alimentación de servos. Verifícalos contra este proyecto antes de usarlos.
- Alimentación: **dos baterías Li-ion 2S independientes de 7.4 V, 3000 mAh, 15C** (PCEONAMP XY30152T). Una en CTRL (Raspberry y chips) y otra en LOAD (servos). Cargadas llegan a 8.4 V, dentro de los 7 a 8.4 V que indica Freenove. No están conectadas en serie ni en paralelo.
- Los 15C describen lo que anuncia la batería, no lo que soporta el shield. No uses ese dato para aumentar velocidad, carga o cantidad de servos moviéndose a la vez.

| Pata | Coxa | Fémur | Tibia |
|---|---|---|---|
| 1 | 15 | 14 | 13 |
| 2 | 12 | 11 | 10 |
| 3 | 9 | 8 | 31 |
| 4 | 22 | 23 | 27 |
| 5 | 19 | 20 | 21 |
| 6 | 16 | 17 | 18 |

Cabeza: pan = 29, tilt = 28. Está entre las patas 3 y 4: **ese es el frente**.

Calibración actual: 90° = 1500 µs, 10 µs por grado, límites de 50° a 120°.

## 3. Geometría (mm)

No copies la cinemática, las medidas ni los ángulos de Freenove: corresponden a otras patas.

Coxa LC = 51, fémur L1 = 65, tibia L2 = 121.

Marco del cuerpo: **X hacia la cabeza, Y hacia la izquierda del robot, Z arriba**. El diagrama original pone el frente entre las patas 1 y 6; aquí ya está convertido a mi frente.

| Pata | Cadera X | Cadera Y | Dirección radial |
|---|---|---|---|
| 1 (atrás izquierda) | -110.4 | 58.4 | 135° |
| 2 (centro izquierda) | 0 | 90.8 | 90° |
| 3 (frente izquierda) | 110.4 | 58.4 | 45° |
| 4 (frente derecha) | 110.4 | -58.4 | -45° |
| 5 (centro derecha) | 0 | -90.8 | -90° |
| 6 (atrás derecha) | -110.4 | -58.4 | -135° |

Incluye en la lista de pruebas físicas que yo confirme que, mirando desde atrás hacia la cabeza, las patas 1, 2 y 3 quedan a la izquierda.

Cinemática inversa por pata, con `r` radial desde la cadera, `t` tangencial y `z` vertical (negativo hacia abajo):

```
L0 = hypot(r, t) - LC
L3 = hypot(L0, z)
phi_t   = acos((L1² + L2² - L3²) / (2·L1·L2))     # ángulo interior de la rodilla
phi_f   = acos((L1² + L3² - L2²) / (2·L1·L3))
gamma_f = atan2(z, L0)

coxa  = 90 + signo_coxa · atan2(t, r)
femur = phi_f + gamma_f + 104
tibia = phi_t - PHI_TIBIA_A_90 + 90
```

- Al aumentar, el fémur sube y la tibia se abre hacia afuera. Son ángulos geométricos; cada servo necesita su propio `signo` y `trim` configurables. No supongas que las patas izquierdas y derechas están invertidas: usa los resultados guardados del Servo Test Center; lo que falte queda "sin calibrar", bloquea el modo físico y se completa desde la web.
- Si el punto es inalcanzable o sale de límites, **rechaza el movimiento completo**. No recortes ángulos individuales, porque deformaría la postura.

### Montaje de la tibia

| Montaje | PHI_TIBIA_A_90 |
|---|---|
| Diagrama original | 113 |
| Actual: a 90°, fémur y tibia quedan rectos | ~154 |
| Recomendado: brazo del servo girado 3 dientes hacia el piso | ~110.8 |

Con el montaje actual, estar de pie exige una tibia de ~26° y caminar llega a ~0°. **Bloquea el modo físico de patas hasta que yo confirme el nuevo montaje en las seis**, y guarda el valor en configuración.

Casos de prueba con PHI_TIBIA_A_90 = 113 (pata radial, t = 0):

| r, z | Coxa, fémur, tibia |
|---|---|
| 133, -135.2 | 90, 90, 90 |
| 116, -121 | 90, 104, 67 |

Con el montaje recomendado, la segunda postura da ~69° de tibia.

### Límites iniciales propuestos (montaje recomendado)

Coxa 65-115°, fémur 80-135°, tibia 35-100°. Pan y tilt conservan los actuales. Son por articulación y deben validarse físicamente: úsalos en simulación. En modo físico siguen vigentes los actuales hasta que yo apruebe los nuevos desde la web, por articulación.

## 4. Movimiento

Postura de pie: r = 116, z = -121. Todo lento, con valores configurables:

| Parámetro | Inicial |
|---|---|
| Velocidad máxima por servo | 30°/s |
| Largo de paso | 20 mm (máximo 30) |
| Altura al levantar la pata | 25 mm |
| Cambio de altura del cuerpo | ±15 mm |
| Giro por ciclo | 5° (máximo 10°) |

- **Usa primero una marcha de una pata por vez (5 apoyadas).** Con un robot supuesto de 2.5 kg, una marcha trípode carga cerca de 6.6 kg·cm en el fémur más exigido, contra 4.7 con cinco patas, sin contar fricción ni aceleración. Deja el trípode deshabilitado hasta que yo lo pruebe.
- Comprueba que el centro de masa proyectado quede dentro del polígono de apoyo con margen; desplaza el cuerpo antes de levantar una pata si hace falta.
- Traslación en cualquier dirección sin girar el cuerpo. El giro es independiente y opcional.
- Trayectorias suaves, con aceleración limitada y actualización estable (objetivo 50 Hz), en un proceso o hilo separado de la visión.
- Acciones: levantarse, agacharse, paso adelante/atrás/izquierda/derecha/diagonales, girar N grados, subir, bajar, bailar (subir y bajar despacio) y saludar.
- Saludar: levanta una pata delantera y mueve la coxa suavemente 2 o 3 veces, con las otras cinco apoyadas.
- El giro es aproximado. Usa el giroscopio para corregir solo si el IMU responde y está calibrado.
- Los servos no informan su posición. El primer pulso puede causar un salto: actívalos escalonados, pata por pata, con el robot sobre un soporte y mi confirmación.
- Calcula la secuencia para levantarse desde el piso. Si no cabe en los límites, dímelo; no la fuerces.

## 5. Seguridad

Prioridad: **emergencia > batería > inclinación > obstáculo > STOP > control manual > gestos > seguimiento**.

- **STOP:** termina de apoyar la pata levantada y mantiene la postura.
- **EMERGENCIA:** corta los servos de inmediato. El robot se cae; la web debe advertirlo.
- Los dos botones siempre visibles y funcionales, aunque la visión o los gestos estén apagados.
- **Conexión:** en control manual continuo, si no llega señal de la web en 500 ms, ejecuta STOP. Solo un cliente controla a la vez.
- **Proceso caído:** el PCA9685 conserva el último pulso. Agrega un watchdog y explica qué ocurre si falla la visión, la web o el controlador.
- **Batería:** lee por separado CTRL y LOAD; confirma qué canal del ADC corresponde a cada una. Avisa bajo 7.0 V. Bajo 6.8 V durante 3 s, agáchate despacio y bloquea el movimiento hasta que yo lo rearme con más de 7.2 V. Filtra las caídas breves. Registra el voltaje mínimo de LOAD durante cada movimiento. Aplica los umbrales a cada batería por separado; basta que una esté baja para bloquear. Si CTRL baja de 6.8 V, agacha primero el robot y después avisa que debo apagar la Raspberry. Si la lectura falla o es imposible, no permitas iniciar movimiento. Umbrales configurables.
- **Inclinación:** si el IMU está disponible y supera 20°, STOP y bloqueo.
- **Ultrasónico:** usa mediana de varias lecturas. Una lectura inválida o vieja no significa "libre".

### Obstáculos

A menos de 35 cm en la dirección de avance:

1. STOP.
2. Mira a ambos lados dentro de los límites de pan y mide.
3. **En manual:** muestra las direcciones libres y espera mi orden. No se mueve solo.
4. **En seguimiento:** como máximo 2 pasos laterales hacia el lado más libre y vuelve a medir. Si no hay salida, se detiene y pasa a INACTIVO.

El sensor solo ve hacia donde apunta la cabeza y el pan actual (50° a 120°) no llega a mirar de lado. Antes de avanzar, apunta la cabeza en la dirección del movimiento si está en su rango. Hacia atrás y a los costados, permite solo pasos cortos y muestra "zona no vista". No presentes esas zonas como seguras.

## 6. Estados y seguimiento

Estados: `DESARMADO`, `INACTIVO`, `MANUAL`, `SIGUIENDO`, `PAUSADO_PALMA`, `EVITANDO`, `ACCION`, `BLOQUEADO`. Una única máquina de estados decide; la web y la visión solo piden acciones.

- El botón **Seguir objetivo** fija a la persona seleccionada o, si no hay selección, a la más centrada. Conserva su ID y no cambia a otra automáticamente. Si la identidad es dudosa, se detiene.
- La cabeza sigue a la persona. El cuerpo se traslada hacia donde apunta el pan, sin girar. Girar el cuerpo para centrar el pan es una opción de la web, apagada al inicio.
- Se detiene a **1 m**. Estima la distancia con el tamaño de la persona en la imagen, calibrado, y con el ultrasónico cuando apunta a ella. Se detiene si cualquiera indica menos de 1 m.
- Al llegar, perder a la persona o quedar sin salida pasa a `INACTIVO`. Para volver a seguir hay que presionar el botón.
- Cualquier orden manual cancela el seguimiento.

### Rendimiento de la visión

Creo que la IA va a ~0.7 FPS. Es insuficiente para seguir a alguien. **Mide primero** captura, detección, manos, codificación y envío de video por separado. Después optimiza según lo medido: procesar solo el fotograma más reciente, menor resolución, modelo ligero o formato optimizado para ARM, separar video de inferencia y alternar personas y manos.

Objetivo: al menos 5 FPS de personas, y de manos cuando estén activas. Si la detección tiene más de 700 ms o baja de 4 FPS sostenidos, el seguimiento físico se detiene y no se puede iniciar. Si no alcanzas el objetivo, dime el máximo medido y las opciones; no relajes el límite.

## 7. Gestos con MediaPipe

Respeta el botón existente que desactiva las manos: apagado significa que **no se ejecuta ningún cálculo de manos**.

| Gesto | Acción | Cuándo vale |
|---|---|---|
| ✋ Palma abierta | Detener y pasar a `PAUSADO_PALMA` | Siguiendo |
| 👌 | Reanudar con la misma persona | Solo en `PAUSADO_PALMA`, si sigue visible |
| ✌️ | Detener, saludar y quedar `INACTIVO` | Siguiendo, en pausa o inactivo |
| 👉 / 👈 | Un paso hacia donde apunta el dedo | Inactivo |
| 👇 | Bajar un poco | Inactivo |
| ☝️ | Subir un poco | Inactivo |

- El modelo incluido de MediaPipe reconoce palma, victoria y dedo arriba. Detecta 👌, 👉, 👈 y 👇 con la geometría de los 21 puntos de la mano.
- **Dirección:** frente al robot, si apunto a mi derecha, se mueve hacia mi derecha, que es la izquierda del robot. Equivale a moverse hacia el lado al que apunta el dedo en la imagen **sin espejo**. Comprueba si la cámara o el video están invertidos.
- Exige confianza mínima y gesto estable: 300 ms para ✋ y 600 ms para los demás, con al menos 2 fotogramas. Cada gesto se ejecuta una vez; hay que retirar la mano y esperar 1.5 s para repetir.
- Siguiendo o en pausa, acepta solo gestos de la persona fijada. Si no se puede asociar la mano, acepta ✋ de cualquiera e ignora el resto.

## 8. Panel web

Integrado al dashboard actual y usable desde el celular:

- Armar/desarmar, modo simulación/físico, STOP y EMERGENCIA.
- Control direccional de 8 direcciones: un toque = un paso; mantener = continuo hasta soltar.
- Giro izquierda/derecha con grados, subir, bajar, levantarse, agacharse, bailar y saludar.
- Seguir objetivo / dejar de seguir y opción de girar el cuerpo.
- Velocidad limitada (baja por defecto).
- Estado actual, motivo de la última detención, voltajes CTRL y LOAD, distancia, FPS, antigüedad de la detección y gesto reconocido.
- Vista simple de las seis patas en simulación, con ángulos y avisos de límite.

El servidor valida todo; no confíes en límites del navegador.

## 9. Fases

**Fase 0. Revisión sin modificar código.** Localiza servos, configuración, visión, manos, batería, ultrasónico, IMU, WebSockets y web. Entrega: qué existe, qué falta, contradicciones con este documento y archivos que tocarás. Máximo una página, al inicio de `PROGRESO_MOVIMIENTO.md`. Luego continúa.

**Fase 1. Cinemática y simulador.** Geometría, límites por articulación, driver simulado y pruebas automáticas. Incluye los casos de la sección 3, ida y vuelta de cinemática directa e inversa, y rechazo de puntos inválidos.

**Fase 2. Marcha y acciones en simulación.** Comprueba todas las direcciones, giros, estabilidad, velocidad y límites.

**Fase 3. Estados, seguridad y panel web, en simulación.** Prueba desconexión, batería baja, sensor inválido, dos clientes y STOP a mitad de un paso.

**Fase 4. Calibración y preparación física (solo software).** Pantalla para signos, trims, µs por grado, límites y confirmación del montaje de cada tibia. El modo físico permanece bloqueado mientras falte algo.

**Fase 5. Visión.** Medición, optimización y seguimiento en simulación, con cámara o video real. La cabeza no se mueve durante tus pruebas.

**Fase 6. Gestos.** Reconocimiento, indicador en la web y acciones en simulación. Pruebas con puntos de mano sintéticos para cada gesto, incluida la dirección sin espejo.

**Fase 7. Obstáculos y cierre.** Evasión en simulación, prueba completa de regresión y documentación breve de uso, configuración y límites conocidos.

**Fase 8. Pruebas físicas, hechas por mí.** Entrega `PRUEBAS_FISICAS.md` y detente. Orden: voltajes y sensores; una pata en el aire; seis patas en el aire; levantarse con apoyo; subir y bajar; desplazar peso; levantar una pata; un paso en cada dirección; giro; saludo; obstáculos; seguimiento; gestos. Para cada prueba indica preparación, botón, resultado esperado, voltaje mínimo y cuándo cortar. No la marques como aprobada sin mi resultado.

## 10. Informe final

Incluye: qué quedó implementado, resultado real de las pruebas, FPS antes y después, qué solo está simulado, qué no pudiste hacer, contradicciones encontradas, cómo iniciar y cómo volver a la versión anterior. Si debo reiniciar el servicio, dame el comando y aclara si ese reinicio puede mover servos.
