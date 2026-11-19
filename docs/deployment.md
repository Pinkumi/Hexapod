# Red y despliegue

Escuchar con `--host 0.0.0.0 --port 8000 --workers 1`. El frontend usa `location.host`, rutas relativas y WebSocket del mismo origen. `pinkupi.local` depende de mDNS; alternativa: `hostname -I` en SSH y `http://IP_ACTUAL:8000`. El hotspot puede aislar clientes o bloquear mDNS. No se modificaron perfiles NetworkManager/SSH ni se abrió acceso a Internet.

Modelo local descargado una sola vez mediante `scripts/download_model.py`. El sistema funciona en LAN sin Internet. No se guardan vídeo/fotos por defecto.

`deploy/hexavision.service` es una plantilla **no habilitada**. No ejecutar `systemctl enable` hasta completar las pruebas de arranque seguro, watchdog y acceso. Arranca desarmado y con cámara/IA apagadas; se activan desde el panel. Para reiniciar el proceso manual, Ctrl+C en su terminal, esperar cierre y ejecutar de nuevo el comando del README. Usar `ss -ltnp 'sport = :8000'` para identificar el propietario antes de detenerlo; no usar `pkill` indiscriminado.

La interfaz actual es para una LAN de confianza y controla motores simulados. La autenticación del futuro control físico está pendiente: no exponer Internet ni añadir actuadores a estas rutas sin ese control.

## Reinicio v0.9

Comprobar el PID dueño del puerto8000 (`ss -ltnp 'sport = :8000'`) y su origen. Si fue iniciado en terminal, detener con Ctrl+C o SIGTERM dirigido solo a ese PID. Esperar salida antes de iniciar otro worker. En la actualización del19/11, SIGTERM quedó esperando; SIGINT posterior terminó la instancia antigua. No se usó killall ni se modificó ningún otro proceso.

Usar `--workers 1 --timeout-graceful-shutdown 5` para acotar espera de conexiones MJPEG al terminar. La plantilla systemd incluye esta opción pero sigue sin instalar/habilitar. Arranque no activa cámara, manos ni servos: cámara/manos se restauraron mediante sus endpoints por estar activas antes de la actualización; los actuadores permanecen bloqueados.
