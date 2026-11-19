# Servo Calibration

## Ensayo en el dashboard

1. Tomar control exclusivo, armar **simulación** y elegir Servo Calibration.
2. Seleccionar uno de los 20 canales. Marcar identificado únicamente como ejercicio de simulación.
3. Guardar neutral, inversión, offset, límites, pulsos, velocidad/aceleración.
4. Probar pasos ±1° (API limita a ±2°), esperar fin de trayectoria antes del siguiente paso.
5. Registrar neutral comandado o deshabilitar el seleccionado. Cambiar de servo deshabilita el anterior.
6. Guardar calibrado cuando se hayan ensayado sus parámetros. Marcha exige los 18 de patas identificados y calibrados. Cabeza exige sus dos ejes por separado.

Se guarda atómicamente en `config/local.calibration.json`, ignorado por Git. La configuración declara scope=simulation. Reiniciar conserva parámetros, pero nunca los ángulos comandados ni el armado. Una configuración corrupta invalida la calibración y muestra error. Las calibraciones simuladas no se utilizarán como autorizaciones físicas.

## Puesta en marcha física pendiente

Primero verificar alimentación, polaridad, tierra, conectores y corte físico según safety.md. Apoyar el cuerpo en una base firme con patas descargadas. Mantener LOAD apagado para diagnóstico y preparación. La primera posición real es desconocida: un software sin encoder no puede garantizar que el primer pulso no cause un salto. Se requiere inspección de brazos, montaje y un procedimiento individual supervisado.

Se solicitará autorización para cada grupo. Identificar un canal con recorrido mínimo, comprobar articulación y sentido, neutral mecánico, límites sin colisiones, corriente y comportamiento; guardar evidencia. No barrer 0–180°. Repetir 18 patas; después cada eje de cabeza. Nunca copiar automáticamente parámetros del simulador al hardware.

Solo tras las 20 pruebas individuales: postura con base, apoyo del peso, reposo, marcha wave de desplazamiento corto, STOP, giros supervisados, y finalmente sensores/autonomía/gestos. No hay endpoint web que omita esta fase.
