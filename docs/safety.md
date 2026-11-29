# Seguridad — pruebas individuales supervisadas

**Actualización29/11/2026 (v0.9.0rc2):** Servo Test Center puede emitir PWM real únicamente con clave local, lease, checklist, referencia mecánica y autorización explícita de un canal. El arranque y PREPARAR PRUEBA no escriben PWM. STOP físico conserva la señal; deshabilitar requiere confirmación aparte. Marcha/IA/gestos siguen aislados en MemoryBus. No se ha emitido PWM durante el desarrollo. Ver [procedimiento actual](servo_calibration.md) y [diagnóstico eléctrico](power_diagnostics.md).

## Registro anterior v0.9.0rc1 (sustituido por la actualización anterior)

La aplicación arranca DISARMED. Ningún constructor ni arranque del servidor abre I²C, GPIO, SPI o inicializa servos. El runtime inyecta solo MemoryBus y LEDs simulados; no existe modo hardware seleccionable por HTTP. La cámara CSI y la IA sí usan hardware real. EMERGENCY_STOP queda enclavada aunque se pida desarmar/cambiar modo; reset explícito deja DISARMED.

STOP cancela órdenes futuras, reduce amplitud de marcha, devuelve apoyos simulados y mantiene postura. E-stop cancela sin esperar transición; no equivale a cortar LOAD. El lease del navegador expira a 2 s; órdenes a 600 ms. El watchdog independiente enclava emergencia si el ciclo se retrasa >500 ms. No garantiza protección ante caída del proceso, bloqueo del kernel o retención de PWM del PCA: se necesita corte físico y supervisión.

## Verificaciones pendientes antes de alimentar/probar

El usuario informa alimentación actual por USB-C, dos baterías desconectadas y conjuntos que cumplen voltaje/corriente. No se recibieron valores medidos ni documentación de química, protección o polaridad. Esperar su aviso; no interpretar esa afirmación como autorización para primer movimiento.

1. Identificar revisión de Spider Shield y placa de conexión, orientación del puente GPIO y conectores SERVO (se necesitan fotografías/serigrafía).
2. Registrar tipo/química de cada conjunto, tensión medida, corriente admisible y protección; verificar contra especificaciones de ambas entradas del shield.
3. Comprobar polaridad con multímetro, tierra común, conexión CTRL/LOAD y estado S1/S2. Confirmar corte accesible.
4. **Evitar alimentación USB-C y CTRL simultánea hasta verificar aislamiento/esquema de esta revisión.** Planificar apagado ordenado y fuente única con el operador. No ordenar encender ambas baterías como primera prueba.
5. LOAD apagado durante diagnóstico. Verificar sensores/Echo a 3.3 V y configuración I²C. La ausencia de /dev/i2c-1 no demuestra ausencia del shield.
6. Autorizar diagnóstico de lectura. Las respuestas I²C solo indican que alguien contestó; no demuestran funcionamiento completo ni alimentación correcta.
7. LEDs con revisión V1 (WS281x/RGB Pi4) o V2 (SPI/GRB), siete LEDs según referencia; brillo inicial bajo tras verificar alimentación. La revisión del shield no es la revisión de la placa LED.
8. Primer servo únicamente con autorización explícita y patas descargadas. Luego calibración por grupos, cuello separado, postura, apoyo, marcha corta y STOP. Autonomía/gestos al final.

No ejecutar `servo.py`, `control.py` o servidor oficial como diagnóstico: inicializan PWM/posiciones y GPIO4. No modificar GPIO4 ni asumir su polaridad de corte sin validar circuito.

El panel es para LAN de confianza. El token de lease evita control concurrente; no autentica personas. Antes del control real deberá validarse autenticación/acceso local además de la puerta eléctrica/mecánica. Las calibraciones del simulador nunca cuentan como validación física.
