# Cinemática y marcha

Ver [movimiento.md](movimiento.md) para el uso. Código: `backend/app/motion/kinematics.py` y `planner.py`.

- Marco del cuerpo: X hacia la cabeza (entre patas 3 y 4), Y a la izquierda, Z arriba. Medidas: coxa 51, fémur 65, tibia 121 mm; caderas y direcciones radiales del plan (§3).
- IK por pata con r radial, t tangencial, z vertical; `femur = phi_f + gamma_f + 104`, `tibia = phi_t − PHI_TIBIA + 90`. Ángulos geométricos: cada servo los convierte con su signo y trim.
- Casos verificados: PHI 113 → (133, −135,2) = 90/90/90 y (116, −121) = 90/104/67; montaje recomendado (110,8) → tibia 69,2°; actual (154) → 26°.
- Un punto inalcanzable o fuera de límites rechaza la postura completa; no se recortan ángulos.
- Marcha de una pata por vez (orden 6-5-4-1-2-3): en cada segmento vuela una pata en arco mientras el cuerpo avanza 1/6 con cinco apoyadas; si el margen del centro de masa baja de 30 mm se desplaza el cuerpo antes. Tiempo por recorrido articular con perfil de rampas cosenoidales y verificación de velocidad.
