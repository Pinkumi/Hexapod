# MPU6050

Driver en `robotics/drivers.py`, dirección 0x68. Constructor sin I/O. WHO_AM_I se consulta en diagnóstico; la prueba local configura alimentación, rangos y filtro tras verificar la identidad. Lectura de 14 bytes, aceleración en g y giro en °/s, filtro complementario de roll/pitch dependiente de dt. Yaw se publica nulo, no como orientación absoluta.

Offsets: 50 muestras quietas y niveladas, eje Z arriba; rechaza dispersión alta y postura no nivelada. Se registran cambios de aceleración >0.5 g. La supervisión simulada detiene control ante roll/pitch >15° o aceleración brusca; estos umbrales son provisionales y deben validarse en banco. No hay balanceo automático agresivo.

Sin muestra reciente (<500 ms), movimiento dependiente de orientación se detiene. La prueba estática local obtuvo 20 muestras reales en la Raspberry Pi. Ver [pruebas de periféricos](hardware.md#pruebas-de-periféricos). Offsets físicos deberán almacenarse tras calibración supervisada; las pruebas unitarias solo validan matemáticas con muestras de ensayo.
