# Cinemática y marcha

`HexapodKinematics` usa milímetros y grados, X lateral, Y frontal, Z arriba. IK 3 DOF con rechazo de posiciones inalcanzables y singularidades; FK permite probar el recorrido inverso. `Geometry` hace configurables longitudes, radios/ángulos de montaje, altura de montaje y alcance neutral.

Referencia matemática Freenove: coxa 33, fémur 90, tibia 110; radios 94/85/94/94/85/94 y ángulos 54/0/−54/−126/180/126°, montaje Z=14. Estas dimensiones no se han medido en el robot. No se ha copiado el algoritmo original; el solver trabaja en coordenadas locales y transforma objetivos de cuerpo con roll/pitch/yaw. El delta angular respecto a neutral se aplica al centro calibrado; la inversión por articulación se determina en calibración.

Gait implementa tripod (duty .6), ripple (.8), wave (5/6). Los apoyos usan interpolación quíntica y el vuelo elevación seno² continua. Se configuran dirección, giro, velocidad, altura, longitud/elevación y frecuencia. Predeterminados conservadores de simulación: wave, 0.15 Hz, 10 mm de paso, 5 mm elevación. El emisor final limita velocidad y aceleración y valida cada ángulo antes de escribir.

`/api/motion/posture` requiere IDLE y calibración de patas, admite altura y actitud ±5°. `/api/greeting/preview?leg=1` (o 6) calcula una secuencia corta y margen geométrico respecto al polígono de cinco apoyos. Siempre devuelve `physical_execution_allowed=false`: no mide contacto, centro de masa ni cargas. El saludo activo usa cabeza/LED; levantar pata permanece bloqueado.

Pruebas: inversa/directa, puntos inalcanzables, continuidad de ciclo, seis patas a lo largo de cada marcha, límites de trayectoria, marcha sostenida y retorno tras STOP. Son validaciones matemáticas; no demuestran estabilidad dinámica real.
