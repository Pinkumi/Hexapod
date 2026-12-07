# Obstáculos y seguimiento

Código: `backend/app/motion/avoidance.py` y `follow.py`. Antes de avanzar en una dirección que la cabeza puede mirar, la apunta, espera 0,4 s y exige una mediana de ≥ 3 lecturas frescas; una lectura inválida o vieja no es «libre». A menos de 35 cm: STOP, mira a la derecha y a la izquierda (límites del pan) y mide. En manual muestra los lados libres y espera la orden; siguiendo da como máximo 2 pasos laterales hacia el lado más libre y vuelve a medir; sin salida → INACTIVO. Atrás y costados: zona no vista, solo pasos cortos.

Seguimiento: persona fijada por ID temporal; cabeza hacia la persona; cuerpo trasladándose hacia el pan sin girar (girar el cuerpo es opcional). Parada a 1 m por imagen (calibrada) o ultrasónico alineado. Visión > 700 ms o < 4 FPS sostenidos → se detiene y no inicia. Ver [movimiento.md](movimiento.md).
