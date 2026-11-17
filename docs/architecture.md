# Arquitectura actual

`CameraService` sigue siendo el único propietario de Picamera2. Su worker captura y codifica una imagen; mantiene solamente el último JPEG y array BGR. Los espectadores MJPEG y el worker de visión leen esos buffers, sin abrir más cámaras. La codificación JPEG sigue en el worker de captura: separar compresión es una optimización pendiente si las mediciones lo requieren.

`VisionService` controla un solo hilo y una sesión ONNX Runtime CPU. Configuración/estado tienen bloqueo corto; el cálculo y la carga del modelo se hacen fuera del bloqueo y del event loop. Un evento solicita apagado y los resultados tardíos se descartan. No se inicia un segundo worker si el anterior aún termina. Estado contiene edad desde la captura y tamaño fuente para el Canvas.

`SimulatedHeadTracker` calcula objetivos de cuello; `TemporalIds` asocia detecciones temporalmente. No existe driver de movimiento real. `main.py` conserva REST/WebSockets y monta los assets estáticos del panel existente; `/ws/telemetry` distribuye cámara, IA y estado del robot. No hay red externa en el procesamiento: descarga del modelo es una acción explícita de instalación.

El simulador de movimiento anterior sigue siendo básico. Watchdog/arbitraje, hardware, sensores, marcha y autonomía son etapas pendientes; no deben conectarse a actuadores hasta completar esas capas y calibración.
