# Diagnóstico eléctrico de las pruebas individuales

## Estado observado el29/11/2026

- Baterías declaradas por el usuario: dos PCEONAMP2S,7.4 V nominales,3000 mAh,15C anunciados; conectadas a CTRL/LOAD del shield. Los servos están sueltos y enchufados al shield, no conectados directamente a las baterías.
- `vcgencmd get_throttled`:0x0. No se encontraron mensajes de undervoltage/throttling/error I²C en la lectura de dmesg realizada. Esto solo describe esa observación sin movimiento.
- No existe `/dev/i2c-1`; `dtparam=i2c_arm=on` está comentado. No se modificó /boot, no se solicitó GPIO ni se hizo reboot. `sudo -n true` pide contraseña, por lo que habilitar I²C requiere al operador.
- PCA0x40/0x41, ADC0x48 e IMU0x68: no comprobados. Voltajes CTRL/LOAD/rail de servos: sin medida disponible. Corriente: no medida.

## Procedimiento sin movimiento

```sh
cd /home/pinkupi/hexapod
.venv/bin/python scripts/servo_test_diagnose.py
```

El comando adquiere el mismo bloqueo de proceso que el emisor y solo lee direcciones conocidas. Si falta el bus informa la causa y termina con código2. No configura frecuencia, GPIO4, posiciones ni LEDs. El bloqueo flock coordina los procesos HexaVision que lo respetan; no puede impedir que un programa externo arbitrario ignore el bloqueo y use I²C. No ejecutar herramientas o servidores Freenove simultáneos.

## Supervisión durante cada prueba

PowerMonitor consulta get_throttled cada0.5 s y dmesg aproximadamente cada5 s. Una lectura desconocida, bits actuales o históricos de throttling, pérdida de PCA o diagnóstico caducado bloquean órdenes. STOP conserva última señal; no compensa un fallo eléctrico. La frecuencia y modo PWM del chip activo se comprueban para detectar reinicio/cambio externo. El estado y logs incluyen alertas y reinicios de la aplicación.

ADC opcional: antes de habilitarlo, contrastar divisor, escala y offset con multímetro, identificar las entradas CTRL/LOAD y fijar umbrales según química/circuito real. Referencia Freenove: canales0/4; no se presupone su correspondencia. El panel permite configurarlos únicamente con salidas deshabilitadas. La configuración ADC se verifica de nuevo por sesión y no se reutiliza como aprobación automática tras reinicio.

Se selecciona la entrada del ADS7830 para la conversión (escritura de comando ADC, no PWM), se validan saturación/estabilidad y se publican voltajes y mínimos. Un valor fuera de rango o caída mayor que la configurada enclava FAULT. Sin ADC contrastado se publica null, nunca un voltaje nominal fingido ni porcentaje de batería. El ADC de entradas no demuestra la tensión regulada en cada conector de servo ni mide corriente.

La ficha [TowerPro MG996R](https://towerpro.com.tw/product/mg996r/) publica4.8–6.6 V para su modelo; no acredita variantes/clones o el voltaje de este shield. Para este ensayo el asistente impone4.8–6.0 V medidos y confirmación de compatibilidad del ejemplar. No deducir que puede usarse directamente una batería2S. Responder sin carga tampoco certifica capacidad para18 motores caminando.
