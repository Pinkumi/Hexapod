# Arquitectura v0.9.0rc1

La cámara CSI y la IA conservan sus servicios anteriores. `CameraService` es el único propietario de Picamera2: vídeo, objetos y manos leen su último frame. No se han cambiado los modelos ni aumentado las frecuencias de inferencia.

`robotics/controller.py` sustituye el estado básico de simulación. Un hilo a 20 Hz arbitra calibración, marcha, cabeza, navegación y solicitudes de gestos. Un segundo hilo comprueba cada 100 ms el avance del ciclo y enclava emergencia si se bloquea más de 500 ms. Se mide jitter por ciclo. FastAPI no ejecuta inferencia ni trayectorias dentro de sus corutinas.

El único emisor de PWM es ServoController/PCA9685. La fábrica web inyecta exclusivamente `MemoryBus`: todas sus escrituras son memoria. Ninguna variable de entorno ni petición HTTP puede convertirla en hardware real. `POST /api/hardware/enable` devuelve 423. Los drivers físicos están preparados para pruebas con buses inyectados, pero la conexión al runtime físico se realizará en la puesta en marcha supervisada. No hay habilitación automática al completar formularios.

`SensorService` permite adquisición separada IMU 20 Hz, ultrasonido 10 Hz y ADC 1 Hz; no abre dispositivos y no está conectado a hardware en esta versión. Sus errores se publican por dispositivo y no terminan el worker. Las pruebas inyectan dispositivos falsos. La telemetría web indica UNAVAILABLE hasta que el operador elija explícitamente un escenario SIMULATED.

El propietario recibe una capacidad aleatoria con lease de 2 s; las órdenes manuales caducan a los 600 ms y se renuevan mientras se mantiene WASD/joystick. La pérdida de lease cancela también cabeza/calibración/autonomía. STOP reduce amplitud de marcha y vuelve al apoyo neutral, con límites de velocidad/aceleración. EMERGENCY_STOP cancela y permanece enclavada. El watchdog de software no sustituye un corte eléctrico externo.

El control actual es para una LAN de confianza: el lease evita concurrencia accidental, pero no es autenticación de usuarios ni protección ante un atacante con acceso a la red. No exponer el servidor al exterior. Antes de habilitar movimiento real se necesita una barrera de acceso y puesta en marcha local apropiada.
