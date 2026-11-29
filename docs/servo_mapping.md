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


## Control físico individual — 29 noviembre 2026

La propuesta de canales se conserva en `commissioning/mapping.py`, con dirección y canal local editables desde Servo Test Center. Se rechazan duplicados. La correspondencia con coxa/fémur/tibia, y con PAN/TILT en los conectores traseros SERVO, sigue sin verificar en el montaje. La cabeza no usa GPIO BCM directo.

Cada configuración física se guarda en config/local.servo-mapping.json; contiene conector, pata/articulación, dirección, canal, inversión, offset, referencia angular/pulso, escala µs/grado, límites, velocidad/aceleración y resultados. No se copia config/local.calibration.json del simulador. Los20 estados físicos siguen SIN PROBAR. Solo una confirmación visual posterior a la prueba cambia a VERIFICADO.

El nuevo driver configura únicamente el chip seleccionado, conserva FULL_OFF en los demás canales y emite una única señal. Según [NXP PCA9685](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf), ALL_LED_OFF es una escritura colectiva; no debe tratarse como una máscara independiente que se libera al final. Se corrigió también ese detalle en el helper anterior, que continúa utilizado únicamente por el simulador. PRE_SCALE121 con oscilador nominal25 MHz produce aproximadamente50.03 Hz; los ticks se calculan con ese divisor. Oscilador físico y pulsos en osciloscopio aún no medidos.
