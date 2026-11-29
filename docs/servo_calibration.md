# Servo Test Center — pruebas físicas individuales

Esta sección es distinta de Servo Calibration, que sigue siendo simulación. Solo Servo Test Center usa el bus real. No hay marcha física, saludo, gestos ni movimientos de grupo. Al abrir la página, arrancar FastAPI o pulsar PREPARAR PRUEBA no se envía PWM.

## Antes de usarlo

Los servos están sueltos según confirmó el operador el 29/11/2026. Sujetar sus carcasas y dejar el eje libre; no sujetar el brazo con la mano durante un comando. Las baterías van a CTRL/LOAD y los servos a los conectores del shield. Sigue pendiente medir la tensión en la salida de tres pines y resolver alimentación USB-C/CTRL. Que los servos no tengan carga no certifica seguridad eléctrica.

El primer pulso puede causar un salto hacia una posición inicialmente desconocida. No usar un centro universal de 90°. Con el brazo desacoplado o el servo suelto sujeto, acordar una referencia mecánica/pulso segura del modelo real y un margen pequeño. Registrar la referencia y límites antes de autorizar. Los grados son objetivos estimados a partir de la relación µs/grado configurada, no lecturas de posición.

## Preparación de acceso y diagnóstico

1. Si no existe /dev/i2c-1, habilitar I²C con `sudo raspi-config` → Interface Options → I2C. Alternativa: `sudo raspi-config nonint do_i2c 0`. Si solicita reiniciar, hacerlo con cargas apagadas y sin pruebas activas. No ejecutar los ejemplos Servo.py de Freenove.
2. Iniciar HexaVision normalmente con un único worker. Abrir http://pinkupi.local:8000 y Ctrl+F5.
3. Por SSH: `.venv/bin/python scripts/servo_test_access.py`. Pegar la clave solo en el campo de Servo Test Center, no en el chat. Se conserva en memoria de la pestaña; no en localStorage. El archivo local tiene permisos 0600 y está ignorado por Git. Es acceso para una LAN de confianza; no sustituye HTTPS ni un sistema multiusuario.
4. Pulsar Tomar control. Desarmar el controlador de simulación. Diagnóstico sin PWM consulta solo 0x40/0x41/0x48/0x68 y get_throttled, y registra el resultado. Una respuesta I²C no identifica de manera inequívoca un PCA ni acredita la conexión del motor.
5. Confirmar checklist con medidas reales, soporte/eje libre, polaridad, tierra, corte físico y fuentes. La primera fase acepta 4.8–6.0 V medidos en la alimentación del servo y exige compatibilidad confirmada del servo concreto; no es una afirmación de que esa sea la tensión del shield.

## Primer canal

1. Seleccionar `leg1_coxa`, referencia lógica15 → dirección0x41, canal local15. Es una propuesta de asignación: seguir físicamente el cable y etiquetar el servo. No afirmar que es coxa hasta confirmarlo.
2. Guardar dirección/canal, etiqueta de articulación, conector, referencia angular y pulso, escala, inversión, offset, límites y velocidad. Los campos de referencia empiezan vacíos. La referencia debe incluir la transformación final de offset/inversión.
3. Pulsar PREPARAR PRUEBA. Se leen ambos PCA y todos sus registros de canal; se rechaza cualquier salida previa desconocida, inversión o reloj externo inesperado. No se escribe configuración/PWM. Preparación válida60 s, vinculada a la sesión exclusiva.
4. Revisar en pantalla el único servo, dirección/canal, ángulo y pulso calculado. **Solo con autorización explícita del operador**, marcar «Autorizo ahora el primer pulso…» y pulsar **APLICAR REFERENCIA · PWM REAL**. Esta es la primera acción que configura el chip y habilita una señal. La autorización se consume una vez incluso si hay error; nunca se reintenta automáticamente.
5. Observar. Si es seguro, pulsar MOVER+ con 1° o menos (máximo2°), esperar y después MOVER−. Son órdenes individuales; no hay repetición por mantener pulsado ni cola de movimientos.
6. Confirmar ambos sentidos y servo esperado, escribir observación y MARCAR COMO VERIFICADO. El software exige dos pasos terminados en sentidos opuestos, pero solo la observación del operador acredita respuesta. Un ACK del PCA no comprueba que el servo se movió. Si falla, DETENER y registrar FALLÓ.
7. Confirmar soporte seguro y Deshabilitar SOLO el servo seleccionado antes de preparar otro. No hay corte indiscriminado de los20 canales. Repetir coxa/fémur/tibia por pata, patas1→6. Cabeza después, salvo autorización específica para anticiparla; ejes separados y cables CSI/ultrasonido con holgura.

## STOP, emergencia y fallos

STOP cancela trayectoria y autorización, conserva la señal en la última posición comandada. No manda volver automáticamente a la referencia. Para continuar después de STOP es necesario deshabilitar y preparar/autorizar de nuevo. Emergencia queda enclavada hasta revisión/reset; reset nunca aplica PWM. Si el software no responde o hay ruido/calor/bloqueo, usar el corte físico LOAD. No desconectar conectores energizados.

Watchdog de control y lease del operador cancelan órdenes. Una operación de kernel/I²C bloqueada no puede ser interrumpida a mitad por Python, y el PCA conserva su señal tras caída del proceso; la telemetría usa una instantánea sin bloquear y los controles se deshabilitan cuando está ocupada/caducada. Esto no sustituye un corte eléctrico físico. Tras reiniciar, no se reanuda PWM: se exige diagnosticar cualquier señal retenida antes de otra prueba.

## Persistencia

`config/local.servo-mapping.json`: mapa físico, referencias provisionales y estado SIN PROBAR/EN PRUEBA/VERIFICADO/FALLÓ. No se importa la calibración simulada. Editar configuración invalida el resultado anterior. Una prueba EN PRUEBA encontrada al arrancar queda sin verificar.

`config/local.servo-tests.jsonl`: eventos con fecha UTC, boot_id, servo/canal, configuración y checklist del operador, inicio/fin comandados, duración, voltajes disponibles y mínimos por paso, throttling, cancelaciones y resultado visual. Descargar registro JSON devuelve los últimos200 eventos; el archivo local conserva el historial completo. No contiene claves de acceso ni mediciones inventadas de posición/corriente.

Si se reinicia el servidor mientras el PCA conserva una señal, el diagnóstico bloqueará otra preparación. No se borran registros desconocidos automáticamente. Con LOAD cortado, realizar revisión y, si es necesario, apagado ordenado de la Raspberry y ciclo de alimentación del controlador para que el PCA vuelva a su estado inicial. Volver a diagnosticar antes de autorizar otra referencia; cerrar Uvicorn no reinicia los PCA.
