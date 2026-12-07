# Movimiento: uso, configuración y límites

Estado: **implementado y probado solo en simulación**. Ninguna marcha, acción, seguimiento ni gesto se ha ejecutado con los servos reales. El modo físico está bloqueado hasta completar la calibración (ver abajo).

## Uso desde la web

1. **Movimiento → Tomar control** (un navegador a la vez; el lease se renueva solo cada 0,7 s).
2. **Armar**. El robot arranca en el piso: **Levantarse**.
3. **Conducir**: un toque en una flecha = un ciclo (un paso de 20 mm); mantener = continuo hasta soltar. Teclado: W A S D, Q E Z C (diagonales), espacio = STOP. Las flechas rayadas «no vista» son direcciones que la cabeza no puede mirar: solo pasos cortos (10 mm).
4. Giro con grados, subir/bajar (±15 mm), bailar, saludar (pata 3 o 4), desplazar peso, levantar una pata, recentrar, agacharse.
5. **STOP** (estallido amarillo, siempre visible): termina de apoyar la pata levantada y mantiene la postura. **EMERGENCIA** (octágono rojo): corta los servos al instante; en modo físico **el robot cae**. Ambos funcionan sin lease y con la visión apagada.
6. **Seguir persona**: con cámara e IA activas, fija la persona seleccionada (botón «Seguir persona» del panel de visión) o la más centrada. El botón cambia la IA al perfil SEGUIMIENTO.
7. Gestos (con «Activar manos»): ✋ pausa el seguimiento, 👌 lo reanuda, ✌️ detiene y saluda, 👉/👈 un paso lateral, 👇/☝️ bajar/subir. Mantener el gesto 0,3 s (✋) o 0,6 s; para repetir, retirar la mano 1,5 s.

## Estados

`DESARMADO`, `INACTIVO`, `MANUAL`, `SIGUIENDO`, `PAUSADO_PALMA`, `EVITANDO`, `ACCION`, `BLOQUEADO`. Una sola máquina de estados (`backend/app/motion/controller.py`) a 50 Hz. Prioridad: emergencia > batería > inclinación > obstáculo > STOP > manual > gestos > seguimiento.

## Configuración (`config/local.motion.json`, ignorado por Git)

Se edita desde **Calibración** (solo en SIMULACIÓN, desarmado y quieto) y `Parámetros`. Valores iniciales del plan: 30°/s por servo (factor de velocidad 50 % por defecto), paso 20 mm (máx. 30), altura de paso 25 mm, cuerpo ±15 mm, giro 5° por ciclo (máx. 10), postura de pie r = 116 mm, z = −121 mm, margen de centro de masa 30 mm, umbral de obstáculo 35 cm, parada a 1 m, batería: aviso 7,0 V, crítico 6,8 V durante 3 s, rearme > 7,2 V. Trípode: no existe y la configuración no permite activarlo.

## Modo físico (bloqueado)

Requisitos, todos desde la web: seis montajes de tibia confirmados (PHI ≤ 125°; el montaje actual de 154° se rechaza), 20 articulaciones con signo y trim confirmados, ADC CTRL/LOAD configurado y verificado con multímetro, clave local del banco. Luego, con el robot sobre soporte, primer pulso **pata por pata** y cabeza; armar exige las 20 salidas activas. El modo físico no se guarda: al reiniciar vuelve a SIMULACIÓN. Seguir en físico exige calibrar la distancia por tamaño de persona.

## Límites conocidos

- Muy lento por diseño: un ciclo de 20 mm tarda ~34 s al 50 % y ~14 s al 100 %; girar 10° ~68 s.
- Levantarse desde el piso depende de la altura de la cadera con el cuerpo apoyado (supuesto 40 mm, **medirla**): con 40 mm cabe con solo 1° de margen; con ≤ 30 mm no cabe.
- El ultrasónico solo ve hacia donde apunta la cabeza; el pan (50–120°) no llega a mirar de lado: costados y atrás son zona no vista. Al explorar obstáculos mide en diagonal (−40°/+30°).
- Visión: 5,05 FPS de personas con manos activas (mín. 4,67) y 6,2 sin manos, medido en la Pi sin ventilador. Desde 75 °C la IA baja a 0,7 FPS y el seguimiento se detiene.
- Con 640×480 una persona entera no cabe en la imagen a menos de ~2,2 m: la parada a 1 m depende del ultrasónico o de la estimación por ancho (conservadora).
- El giro es aproximado; no se corrige con el giroscopio (yaw no se estima).
- Los gestos son reglas geométricas no validadas con manos reales.
- Posiciones comandadas, no medidas: los servos no informan su ángulo.

## Fallos

Visión caída → el seguimiento se detiene (INACTIVO). Web caída → STOP a los 500 ms (mantener) o 2 s (lease). Ciclo de control bloqueado > 500 ms → el watchdog interno corta los servos. Proceso muerto → el PCA9685 conserva el último pulso (el robot se queda en su postura con fuerza); `scripts/motion_watchdog.py` (opcional, no instalado) corta PWM si ve el latido viejo y el proceso muerto. En cualquier caso, el corte físico de LOAD es la última barrera.
