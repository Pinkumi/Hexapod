# Seguridad

El servidor inicia desarmado. La API actual solo altera estado simulado. E-stop enclava `EMERGENCY_STOP` hasta reinicio explícito, y desarma. Esto es lógica de software, no un corte eléctrico físico. Nunca energizar ni mover actuadores sin revisar alimentación, polaridad, tierra común, Echo a 3.3 V, geometría y calibración; el desarrollo actual no habilita hardware real.

## Estado de integración de visión

La cámara e inferencia son reales. Los ángulos de seguimiento son objetivos simulados y no llegan a buses/actuadores. La protección térmica del worker reduce frecuencia a 75 °C y para IA a 82 °C; no corta energía física. El watchdog/arbitraje y autenticación de control físico aún deben completarse antes de conectar servos. El servicio systemd se entrega como plantilla sin habilitarlo.
