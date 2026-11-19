# Mapeo de referencia — pendiente confirmar conexiones físicas

| Pata | Coxa | Fémur | Tibia |
|---|---:|---:|---:|
| 1 | 15 | 14 | 13 |
| 2 | 12 | 11 | 10 |
| 3 | 9 | 8 | 31 |
| 4 | 22 | 23 | 27 |
| 5 | 19 | 20 | 21 |
| 6 | 16 | 17 | 18 |

Cabeza: canales lógicos 0/1, nombres provisionales head_pan/head_tilt. Confirmar físicamente cuál eje corresponde a cada puerto SERVO trasero. No confundir canales con BCM GPIO.

Canales 0–15 → PCA9685 0x41, canal local igual; 16–31 → 0x40, canal local lógico−16. PWM 50 Hz. Los valores 500–2500 µs de Freenove son referencia, no límites aprobados del montaje. Los perfiles iniciales del simulador limitan comandos a 60–120° y escalan 0–180° a 1000–2000 µs. Estos números tampoco certifican un recorrido físico seguro.

Fuente técnica: [servo.py y control.py oficiales](https://github.com/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi/tree/b7d228cc870b0a802d3768bfcf742f85fa8695f6/Code/Server). Sin importar, copiar o ejecutar sus clases. El controlador original inicializa PWM, GPIO4 y posiciones al construirse; no debe usarse para diagnóstico.
