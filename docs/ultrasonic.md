# Ultrasonido y radar

Referencia Freenove: Trigger BCM27, Echo BCM22. La prueba local está descrita en [pruebas de periféricos](hardware.md#pruebas-de-periféricos). Antes de `Ultrasonic.open(levels_verified=True)` hay que comprobar que la adaptación del shield limita Echo a 3.3 V y que el conector está orientado correctamente.

Driver gpiozero con espera de eco acotada; filtro mediana de hasta cinco muestras, limpieza al cambiar sector o perder continuidad. Al perder el eco se descarta la distancia anterior. Valores nulos, no finitos, <2 cm o >=300 cm son desconocidos; tres fallos producen NO_RESPONSE, que también puede significar ausencia de eco (no prueba que esté desenchufado). No se considera camino libre una lectura inválida.

Cada lectura incluye tiempo y pan comandado, que no equivale a ángulo medido. Cambiar de sector no mezcla medianas. Antes de pruebas reales hay que verificar el tiempo de asentamiento físico de cabeza antes de asignar sector. El radar representa solo medidas sectoriales recientes; espacios sin puntos son desconocidos. No asigna una distancia ultrasónica a cada caja de detección de cámara.
