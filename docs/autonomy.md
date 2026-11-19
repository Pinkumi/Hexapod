# Navegación preliminar

Modo AUTONOMOUS explícito, armado simulado, 18 patas calibradas, lease de operador vivo, IMU/batería fiables. Distancia frontal válida y fresca (<500 ms), cuello orientado frontal. Se detiene al perder lectura. Referencias provisionales: STOP 35 cm, reducir velocidad por debajo de 65 cm; se configuran en AutonomousNavigation y deben ajustarse a medidas reales.

Ante obstáculo detiene avance y solicita escaneo de cabeza (si ambos ejes están calibrados). Radar guarda sectores recientes, sugiere el sector despejado con más distancia. **No ejecuta el giro autónomo de evasión todavía:** un haz ultrasónico no acredita el espacio barrido por las patas; faltan ensayos de huella y estabilidad. No retrocede automáticamente. Este límite se publica como SCAN_REQUIRED y debe permanecer hasta puesta en marcha.

La inyección de sensores del dashboard es exclusivamente una herramienta de simulación. No genera distancias ficticias basadas en los ángulos de cuello ni las presenta como medidas. Su pan permanece el indicado por el escenario; pruebas de sectores pueden inyectarse por API. La parada de emergencia o puño cancela autonomía, y la aplicación no reanuda por sí sola.
