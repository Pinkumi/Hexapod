# Pruebas físicas del movimiento

Las haces tú. Nada de esto se ha probado en el robot: todo el software se verificó solo en simulación. No marques una prueba como aprobada sin observarla. Anota el resultado en la línea **Resultado** de cada una.

**Reglas para todas las pruebas**

- Ten a mano el **corte físico de LOAD**. Es la última barrera: STOP y EMERGENCIA son de software.
- **STOP** (estallido amarillo) termina de apoyar la pata y mantiene la postura. **EMERGENCIA** (octágono rojo) corta las señales al instante: **el robot cae**. Úsala solo con el robot sobre el soporte o sostenido.
- Voltaje: inicia cada prueba solo con CTRL y LOAD **≥ 7,4 V** en Movimiento → Telemetría. El software avisa bajo 7,0 V y, bajo 6,8 V durante 3 s, se agacha y bloquea. Anota la «LOAD mínima último mov.» tras cada prueba.
- Corta (STOP; si no basta, LOAD) ante: dirección contraria a la esperada, servo que zumba o se calienta, choque entre piezas, cable tirante, LOAD < 6,8 V o una caída mayor de 0,5 V en un movimiento, olor o ruido extraño, robot que se inclina más de lo esperado.
- Una persona opera la web y otra sostiene o vigila el robot.

## 0. Requisitos previos (una vez)

1. **Reiniciar el servidor con el código nuevo** (ver el informe final; el reinicio no mueve servos). Recarga el navegador.
2. **Montaje de tibias**: gira el brazo del servo de cada tibia 3 dientes hacia el piso (seis patas). En Calibración → Montaje de tibias, elige «Recomendado (110,8)» (o «Medido» con tu PHI) y marca «Montada» en cada pata.
3. **Marco del cuerpo**: mirando desde atrás hacia la cabeza, confirma que las **patas 1, 2 y 3 quedan a la izquierda** y la cabeza entre las patas 3 y 4. Resultado: ______
4. **Altura de la cadera en el piso**: con el cuerpo apoyado en el piso, mide la altura del eje del fémur sobre el suelo y escríbela en Calibración → Otros datos. Con 40 mm (valor supuesto) levantarse cabe con solo 1° de margen; con ≤ 30 mm no cabe. Valor medido: ______ mm
5. **ADC**: con un multímetro identifica qué entrada del ADS7830 (0 o 4) es CTRL y cuál LOAD y el fondo de escala del divisor. Escríbelo en Calibración → Baterías y marca la verificación. Compara la lectura del panel con el multímetro (diferencia aceptable ≤ 0,1 V). CTRL: ______ V (panel ______) · LOAD: ______ V (panel ______)
6. **Signo y trim de las 20 articulaciones** (Calibración → Articulaciones), con el robot sobre el soporte y el banco de servos (un canal a la vez):
   - Mueve el canal un paso positivo. Signo **+1** si: la coxa gira en sentido antihorario visto desde arriba; el fémur **sube**; la tibia se **abre hacia afuera**; el pan mira a la **izquierda del robot**; el tilt mira **hacia arriba**. Si ocurre lo contrario, **−1**.
   - Trim: a 90° de servo deben verse, con el montaje recomendado: coxa en la dirección radial de su cadera; fémur unos 14° por debajo de la horizontal; ángulo interior de la rodilla ≈ 110,8°; pan al frente; tilt horizontal. Corrige con el trim (±15°) y marca «Confirmar».
7. **Límites nuevos**: si el fémur quedó con signo +1, aprueba los límites nuevos de fémur (80–135°) y tibia (35–100°) de las seis patas; con los actuales (50–120° de servo) levantarse desde el piso no cabe. Aprueba solo después de comprobar en el banco que el recorrido está libre.
8. **Ultrasónico**: comprueba que Echo llega limitado a 3,3 V y marca la casilla en Calibración → Otros datos. Sin esto, en modo físico no hay distancia válida: se rechaza avanzar y solo se permiten pasos cortos hacia atrás y a los costados.
9. Opcional: IMU calibrada (nivelada e inmóvil) y watchdog externo (`deploy/hexavision-watchdog.service`, decisión tuya).

Cuando Calibración → Modo físico muestre todo en verde, sigue.

## 1. Voltajes y sensores

- **Preparación**: robot sobre el soporte, LOAD encendido, modo SIMULACIÓN. Clave local en Calibración. Tomar control.
- **Botón**: Calibración → «Cambiar a FÍSICO» (no envía pulsos). Mira Movimiento → Telemetría.
- **Esperado**: CTRL y LOAD coinciden con el multímetro (±0,1 V); «Sensores: REAL»; inclinación cercana a 0° con el robot nivelado (si la IMU está habilitada); distancia ultrasónica coherente con un objeto a 30 cm y a 60 cm. La EMERGENCIA no debe cambiar nada (no hay salidas activas).
- **Voltaje mínimo**: CTRL y LOAD ≥ 7,4 V.
- **Cortar si**: lecturas imposibles o saltos > 0,3 V con el robot quieto.
- **Resultado**: ______

## 2. Una pata en el aire

- **Preparación**: robot sobre el soporte con todas las patas libres; modo FÍSICO; casilla «sobre un soporte» marcada.
- **Botón**: Calibración → Primer pulso escalonado → «Pata 1».
- **Esperado**: solo se mueven los tres servos de la pata 1, con un salto pequeño hacia 90° de servo (coxa radial, fémur ~14° bajo la horizontal, rodilla ≈ 110,8°) y la pata se mantiene firme. «3 de 20 salidas activas». Mantén 30 s y toca los servos: tibios está bien, calientes no.
- **Voltaje mínimo**: LOAD ≥ 7,2 V durante el pulso. Anota la caída.
- **Cortar si**: se mueve otra pata, el salto es grande o golpea el soporte, zumbido sostenido.
- **Después**: «Volver a SIMULACIÓN» con «Robot apoyado o sujeto» marcado (retira las señales).
- **Resultado**: ______

## 3. Seis patas en el aire

- **Preparación**: como la prueba 2. FÍSICO.
- **Botón**: Pata 1, 2, 3, 4, 5, 6 y Cabeza, de a uno, esperando a que cada una se asiente. Luego Movimiento → «Armar» → «Agacharse» (sobre el soporte) → «Levantarse» → «Agacharse».
- **Esperado**: cada grupo hace su primer pulso sin mover a los demás. «Armar» solo funciona con las 20 activas. «Agacharse» abre las patas hacia la postura de piso y «Levantarse» las lleva a la postura de pie, despacio (≤ 15°/s al 50 %), sin choques. El panel muestra las patas iguales a lo que ves.
- **Voltaje mínimo**: LOAD ≥ 7,0 V durante el movimiento.
- **Cortar si**: alguna articulación va al revés (signo mal calibrado), patas que se cruzan o golpean el soporte.
- **Resultado**: ______

## 4. Levantarse con apoyo

- **Preparación**: tras «Agacharse» en el aire, apoya el robot en el piso con el cuerpo tocando el suelo. Una persona con las manos cerca del cuerpo, sin sostenerlo.
- **Botón**: Movimiento → «Levantarse».
- **Esperado**: el cuerpo sube recto hasta la postura de pie (pies a 116 mm de cada cadera, cadera a 121 mm del suelo) sin que los pies resbalen mucho. Postura «de pie».
- **Voltaje mínimo**: LOAD ≥ 7,0 V (es el momento de mayor carga; anota el mínimo).
- **Cortar si**: el cuerpo no despega o se inclina, un fémur cede, LOAD < 6,8 V. STOP lo deja en postura intermedia; «Agacharse» lo baja por la misma trayectoria.
- **Resultado**: ______

## 5. Subir y bajar

- **Preparación**: de pie, piso plano.
- **Botón**: «▲ Subir» tres veces (+15 mm) y «▼ Bajar» seis veces (−15 mm); luego vuelve a 0.
- **Esperado**: cambios de 5 mm suaves; al llegar a ±15 mm el servidor rechaza más.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: el cuerpo se inclina hacia un lado (trims o signos), o tiembla.
- **Resultado**: ______

## 6. Desplazar peso

- **Preparación**: de pie.
- **Botón**: Acciones → «Desplazar hacia» Adelante, Izquierda, Atrás, Derecha → «Desplazar peso» (cada vez).
- **Esperado**: el cuerpo se mueve 15 mm en esa dirección con los seis pies quietos y vuelve.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: un pie se arrastra, el cuerpo se va en otra dirección (revisa el marco del cuerpo).
- **Resultado**: ______

## 7. Levantar una pata

- **Preparación**: de pie, mano cerca del cuerpo.
- **Botón**: «Pata a levantar» 1…6 → «Levantar pata», una por vez.
- **Esperado**: si hace falta, el cuerpo se desplaza primero hacia el centro del apoyo; la pata sube 25 mm y baja; las otras cinco no se mueven en el suelo y el robot no se inclina.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: el cuerpo se ladea hacia la pata levantada (centro de masa distinto del supuesto en el centro del cuerpo: avísame; se ajusta `motion.com_offset_mm` en `config/local.motion.json`), un fémur de apoyo cede.
- **Resultado** (anota por pata): 1 ___ 2 ___ 3 ___ 4 ___ 5 ___ 6 ___

## 8. Un paso en cada dirección

- **Preparación**: de pie, 1 m libre alrededor; ultrasónico verificado para poder avanzar.
- **Botón**: un toque en cada flecha: ↑ ↗ → ↘ ↓ ↙ ← ↖. Luego mantener ↑ 3 ciclos y soltar.
- **Esperado**: una pata por vez (orden 6-5-4-1-2-3), cinco siempre apoyadas, el cuerpo avanza 20 mm hacia adelante sin girar; las flechas «no vista» dan pasos de 10 mm. Antes de avanzar, la cabeza mira al frente y mide. Al soltar, termina de apoyar la pata y se detiene (puede quedar a mitad de ciclo). Un ciclo dura ~34 s al 50 %.
- **Voltaje mínimo**: LOAD ≥ 7,0 V; anota el mínimo de un ciclo.
- **Cortar si**: el robot gira al trasladarse, dos patas en el aire a la vez, pies que se arrastran, inclinación.
- **Resultado**: ______

## 9. Giro

- **Preparación**: de pie, espacio libre alrededor.
- **Botón**: Grados 5 → «⟲ Izq.»; luego 15 → «Der. ⟳».
- **Esperado**: gira aproximadamente lo pedido (el giro no se mide; anota el ángulo real con una marca en el piso), en ciclos de 5°.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: se traslada además de girar o una pata choca con otra.
- **Resultado**: pedido 5° → real ___°; pedido 15° → real ___°

## 10. Saludo

- **Preparación**: de pie, espacio delante.
- **Botón**: «Pata del saludo» 3 → «Saludar»; luego 4.
- **Esperado**: desplaza el cuerpo si hace falta, levanta la pata delantera (~35 mm) y mueve la coxa ±12° tres veces, con las otras cinco apoyadas; luego apoya. STOP durante el saludo apoya la pata de inmediato.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: el robot se inclina hacia adelante.
- **Resultado**: ______

## 11. Obstáculos

- **Preparación**: de pie; una caja frente a la cabeza a 30 cm; luego a 60 cm.
- **Botón**: toque en ↑ con la caja a 30 cm. Después, con la caja a 60 cm, mantener ↑ y acercar la caja a 25 cm mientras camina.
- **Esperado**: con 30 cm rechaza avanzar, mira a la derecha y a la izquierda y muestra los lados libres en Telemetría → Obstáculos; no se mueve solo. Caminando, al acercar la caja: STOP apoyando la pata y exploración. Lecturas inválidas nunca cuentan como libre.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: sigue avanzando con la caja a menos de 35 cm.
- **Resultado**: ______

## 12. Seguimiento

- **Preparación**: cámara e IA activas (perfil SEGUIMIENTO). Primero **calibra la distancia**: una sola persona de pie, completa en la imagen, a 2 m medidos → Seguir persona → Calibrar distancia. Robot de pie, persona a ~3 m.
- **Botón**: «Seguir objetivo». Después: la persona se queda quieta; luego sale del campo de visión; luego otra persona cruza delante.
- **Esperado**: la cabeza sigue a la persona y el cuerpo se traslada hacia donde apunta el pan, despacio. Se detiene a 1 m (por ultrasónico o imagen) y pasa a INACTIVO. Si la persona desaparece 1 s, si otra se superpone o si la IA baja de 4 FPS, se detiene. Volver a seguir exige el botón. Mira la temperatura: desde 75 °C la IA baja a 0,7 FPS y el seguimiento se detiene.
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: avanza a menos de 1 m, cambia de persona sin detenerse.
- **Resultado**: FPS sostenidos ___; distancia real al detenerse ___ m; ______

## 13. Gestos

- **Preparación**: «Activar manos»; persona a 1,5–2 m de frente, mano a la altura del pecho. Robot de pie.
- **Botón**: ninguno; gestos frente a la cámara: siguiendo, ✋ (pausa) y 👌 (reanuda); ✌️ (detiene y saluda); en INACTIVO, apunta con el índice a **tu** derecha (el robot debe ir a **su** izquierda), 👇 y ☝️.
- **Esperado**: la etiqueta del gesto aparece sobre la mano y en Movimiento → Gesto, con su progreso. Cada gesto actúa una vez; para repetir, retira la mano 1,5 s. Siguiendo, los gestos de otra persona se ignoran (salvo ✋ si la mano no se puede asociar).
- **Voltaje mínimo**: LOAD ≥ 7,0 V.
- **Cortar si**: un gesto mueve el robot en la dirección contraria o actúa repetidamente.
- **Resultado**: ✋ ___ 👌 ___ ✌️ ___ 👉/👈 (dirección correcta) ___ 👇 ___ ☝️ ___
