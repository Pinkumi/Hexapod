# Resultados físicos — 29 noviembre 2026

**Ningún servo se ha movido en esta sesión. 0/20 verificados.**

Los servos están sueltos según el operador. Falta I²C habilitado, lectura de ambos PCA, tensión medida en el rail, referencia mecánica y autorización específica del primer pulso. No confundir los ensayos de software con evidencia física.

| Servo propuesto | I²C | Canal local | Resultado |
|---|---|---:|---|
| leg1_coxa | 0x41 | 15 | SIN PROBAR |
| leg1_femur | 0x41 | 14 | SIN PROBAR |
| leg1_tibia | 0x41 | 13 | SIN PROBAR |
| leg2_coxa | 0x41 | 12 | SIN PROBAR |
| leg2_femur | 0x41 | 11 | SIN PROBAR |
| leg2_tibia | 0x41 | 10 | SIN PROBAR |
| leg3_coxa | 0x41 | 9 | SIN PROBAR |
| leg3_femur | 0x41 | 8 | SIN PROBAR |
| leg3_tibia | 0x40 | 15 | SIN PROBAR |
| leg4_coxa | 0x40 | 6 | SIN PROBAR |
| leg4_femur | 0x40 | 7 | SIN PROBAR |
| leg4_tibia | 0x40 | 11 | SIN PROBAR |
| leg5_coxa | 0x40 | 3 | SIN PROBAR |
| leg5_femur | 0x40 | 4 | SIN PROBAR |
| leg5_tibia | 0x40 | 5 | SIN PROBAR |
| leg6_coxa | 0x40 | 0 | SIN PROBAR |
| leg6_femur | 0x40 | 1 | SIN PROBAR |
| leg6_tibia | 0x40 | 2 | SIN PROBAR |
| head_pan | 0x41 | 0 | SIN PROBAR |
| head_tilt | 0x41 | 1 | SIN PROBAR |

Pruebas de alimentación bajo carga, postura y marcha: NO EJECUTADAS.

El registro vivo se conserva en config/local.servo-tests.jsonl y el mapa físico en config/local.servo-mapping.json, ambos locales e ignorados por Git. Las confirmaciones del operador desde el panel deben reflejarse en esta tabla después de completar cada etapa.
