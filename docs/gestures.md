# Gestos

Código: `backend/app/motion/gestures.py`. Reglas geométricas sobre los 21 puntos de MediaPipe (el proyecto no incluye el clasificador de gestos de MediaPipe): ✋ palma, 👌 OK, ✌️ victoria, 👉/👈 índice horizontal, 👇/☝️ índice vertical. Confianza ≥ 0,8; ✋ estable 300 ms y el resto 600 ms con ≥ 2 fotogramas; una ejecución por gesto y 1,5 s sin mano para repetir.

La imagen no está en espejo: un dedo hacia la derecha de la imagen mueve el robot a su derecha. Siguiendo o en pausa solo cuentan las manos dentro de la caja de la persona fijada; una mano sin asociar solo puede pausar (✋). Acciones y estados en [movimiento.md](movimiento.md). Sin validar con manos reales.
