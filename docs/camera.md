# Cámara CSI

La OV5647 se verificó en el host el 17 noviembre 2026. El sandbox de desarrollo ocultaba los dispositivos y por eso los diagnósticos anteriores indicaban ausencia. Picamera2 del sistema funciona dentro del venv con `include-system-site-packages = true`.

`CameraService` conserva una única instancia Picamera2 y un worker que mantiene el último JPEG y array BGR. Los espectadores de `/stream.mjpg` comparten imágenes, e inferencia consume el array sin abrir otra cámara. Inicio/apagado/configuración no se ejecutan en el event loop. Un error se expone en status sin cerrar FastAPI.

El panel admite 640×480, 1296×972 y 1920×1080 con calidad JPEG 30..95; la prueba medida usa 640×480 y calidad 75. La API admite rotación 0/90/180/270. Apagar cámara o cambiar resolución cancela IA; para reanudar pulsa Activar IA. Apagar solo IA mantiene la captura.

Instalación del sistema cuando falte: `sudo apt install --no-install-recommends python3-picamera2 python3-opencv`. No instalar otra versión de OpenCV/NumPy por pip encima de las librerías de cámara sin comprobar compatibilidad. Referencias: [cámara Raspberry Pi](https://www.raspberrypi.com/documentation/accessories/camera-software.html) y [Picamera2](https://github.com/raspberrypi/picamera2).
