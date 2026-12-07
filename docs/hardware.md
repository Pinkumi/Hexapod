# Hardware y auditoría

Entorno: Raspberry Pi OS Lite/Debian 13, ARM64, Python 3.13.5. `rpicam-hello --list-cameras`: no cameras available. No nodos I²C/GPIO visibles en esta sesión. No se comprobó presencia física de shield, dirección I²C, sensor CSI, nivel Echo, revisión de LEDs ni alimentación. La sesión no permite inferir conexiones por el mapeo de referencia proporcionado.

Fuentes de referencia: [documentación oficial FNK0052](https://docs.freenove.com/projects/fnk0052/en/latest/) y [repositorio oficial](https://github.com/Freenove/Freenove_Big_Hexapod_Robot_Kit_for_Raspberry_Pi). El repositorio declara licencia CC BY-NC-SA 3.0; este proyecto no copia código. Su historial indica diferencias de drivers/LED por versiones de Raspberry Pi y placa de conexión; verificar versión antes de implementar.

## Actualización 17 noviembre 2026

OV5647 CSI confirmada en el host mediante rpicam y capturas Picamera2. Las ausencias observadas antes eran desde el sandbox, que no expone DMA/vídeo. No se ha hecho auditoría eléctrica del shield ni se ha habilitado PWM. La inferencia local ya usa frames reales; sensores y movimiento permanecen sin conexión física.

## Auditoría 19 noviembre 2026 — v0.9

Baseline limpio: `87efe16`. Se preserva el historial; rama local de respaldo antes de v0.9. Solo se encontró Uvicorn PID 1637 iniciado desde terminal de VS Code; no se encontraron procesos Python de control Freenove ni pigpiod. Esto no garantiza ausencia de cualquier otro consumidor: comprobar de nuevo antes de puesta en marcha.

El host expone gpiochip0/1/4, pero no `/dev/i2c-1`. No se solicitó ningún GPIO, escaneo I²C ni cambio en /boot. El estado del shield es **sin verificar**, no «ausente». Baterías desconectadas por instrucción del usuario y Raspberry alimentada por USB-C.

Dependencias observadas: Python3.13, FastAPI0.163.1, Pydantic2.14.3, Uvicorn0.54, smbus2 0.4.3, gpiozero2.0.1, gpiod2.2, Picamera2 0.3.39, LiteRT2.3, ORT1.32. No se instalaron nuevos modelos ni librerías pesadas.

Referencia oficial fijada a revisión `b7d228cc870b0a802d3768bfcf742f85fa8695f6`: archivos reales `Code/Server/servo.py`, `pca9685.py`, `control.py`, `server.py`, `ultrasonic.py`, `imu.py`, `adc.py`, `led.py`, `parameter.py`, `spi_ledpixel.py`. Descargados para inspección en /tmp, nunca ejecutados ni importados. El código original inicializa PWM y posiciones; el driver nuevo no lo hace al construirse.

PCA 0x41/0x40 y canales confirmados en **código de referencia**, no conexiones del robot. ADS7830 usa entradas 0 y 4; referencia oficial escala con 5×3 V de fondo de escala, que NO se aplica por defecto: falta medir y calibrar divisor/referencia. Sin calibración se publica raw y voltage=null. No se calcula porcentaje de batería. MPU6050 0x68, trigger27/echo22 y LED según revisión quedan pendientes de comprobación física.

## Pruebas de periféricos

Ejecutar desde el repositorio en la Raspberry Pi. Estas pruebas locales no utilizan
el controlador de marcha ni abren los PCA9685.

- MPU6050 (requiere `smbus2` y acceso a `/dev/i2c-1`). Dejar el robot inmóvil y
  ejecutar `.venv/bin/python scripts/check_peripherals.py mpu`. Comprueba
  WHO_AM_I, toma 20 muestras y verifica que la aceleración y el giro sean
  compatibles con reposo. En la Raspberry Pi 4 se obtuvieron 0.967 g,
  1.505 °/s y 29.22 °C. Esta prueba estática no calibra el sensor.
- Ultrasonido (requiere `gpiozero`, un backend GPIO y acceso al GPIO). Con
  Echo adaptado a un máximo de 3.3 V, colocar un objeto plano a 30 cm y
  ejecutar `.venv/bin/python scripts/check_peripherals.py ultrasonic --echo-3v3 --reference-cm 30`.
  Repetir a una segunda distancia conocida, por ejemplo 60 cm, cambiando el
  valor de referencia. Cada ejecución compara la mediana con la distancia
  indicada y exige al menos cinco ecos válidos distintos.
- LEDs. Leer la revisión en la placa de conexión. Ejecutar
  `.venv/bin/python scripts/check_peripherals.py leds --revision 2` para V2
  (`spidev` y acceso a `/dev/spidev0.0`), o usar `--revision 1` para V1
  (`rpi_ws281x` y permisos de PWM/DMA). La prueba muestra rojo, verde y azul
  al 5% y apaga los siete LEDs antes de pedir confirmación visual.
  [Pruebas de módulos Freenove FNK0052](https://docs.freenove.com/projects/fnk0052/en/latest/fnk0052/codes/tutorial/3_Module_Test.html#led)

Cada ejecución produce un resultado JSON y código de salida 0 cuando pasa.
La interfaz web mantiene los periféricos en simulación.
