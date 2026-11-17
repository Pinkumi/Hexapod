# Visión local verificada

## Modelo y compatibilidad

Se usa **YOLOX Nano FP32 oficial, COCO 80, entrada fija 416×416**, con ONNX Runtime CPU 1.32.0 y dos hilos. El peso mide 3.659.407 bytes. Se conserva en la Raspberry, fuera de Git; `models/manifest.json` fija URL, SHA256, contrato de entrada y licencia Apache-2.0 del proyecto original. `models/YOLOX-LICENSE` conserva el texto de licencia. El adaptador es propio y usa como referencia el contrato del [ejemplo oficial ONNX](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime).

La URL de YOLOv8 ONNX que existía en el proyecto no contenía ese archivo en el release consultado. Se reemplazó el descargador por YOLOX Nano oficial. El decoder antiguo de YOLOv8 queda como código previo no utilizado por el servicio activo. Los pesos Ultralytics requieren revisar [AGPL-3.0 o licencia comercial](https://www.ultralytics.com/license); no se descargaron ni se incluyeron en esta entrega.

Se consultaron wheels oficiales compatibles con CPython 3.13 y Linux AArch64 en PyPI:

| Opción | Resultado y decisión |
|---|---|
| ONNX Runtime 1.32.0 | Wheel ARM64 instalada y ejecutada. YOLOX oficial pequeño y sin exportar con PyTorch. |
| NCNN 1.0.20261020 | Wheel ARM64 disponible; no instalado ni medido. Necesita pesos/exportación compatibles y un adaptador distinto. |
| LiteRT 2.3.0 | Wheel ARM64 disponible; no instalado ni medido. No se añade un segundo runtime sin un modelo validado. |
| MediaPipe 1.2.3 | Wheel ARM64 disponible. Dry-run propuso opencv-contrib-python 5.1 y matplotlib; se canceló antes de instalar para conservar OpenCV del sistema. Manos/saludos pendientes de prueba aislada. |

Fuentes: [ONNX Runtime](https://pypi.org/project/onnxruntime/1.32.0/), [NCNN](https://pypi.org/project/ncnn/), [LiteRT](https://pypi.org/project/ai-edge-litert/), [MediaPipe](https://pypi.org/project/mediapipe/). La existencia de una wheel no prueba calidad ni velocidad en la Pi.

## Ejecución

El servicio reutiliza el array BGR de `CameraService`; no crea Picamera2. Resize con proporción conservada, padding 114 inferior/derecho, BGR float32 0..255, CHW. El decoder aplica grids/strides y objectness×clase; NMS por clase para no suprimir objetos distintos superpuestos. Las cajas se expresan en píxeles del fotograma original.

Perfil inicial ECO para reducir carga. Perfiles: ECO 0,7, BALANCED 1,5 y PERFORMANCE 3 inferencias/s como límites solicitados. **Todos usan la entrada real 416×416 del peso fijo**. No se fingió una comparación 320/416. El worker mide latencia total (preprocesado, modelo y postprocesado), FPS, frames omitidos y recursos reales. Reduce frecuencia a ECO a 75 °C y detiene IA a 82 °C. El vídeo funciona independientemente.

Un único worker mantiene resultados recientes y descarta frames intermedios; detención/configuración invalida resultados en vuelo. Las detecciones caducan a los 2 s desde la captura. El Canvas respeta el tamaño de la imagen, limpia al desconectarse y caduca también sin nuevas notificaciones. MJPEG y detección no están sincronizados exactamente: en escenas rápidas puede haber desplazamiento temporal entre caja y objeto.

## Seguimiento

Asociación temporal por clase y centro con asignación única y caducidad de 2 s. No identifica personas ni conserva identidades entre sesiones. Puede confundir objetivos al cruzarse; no es reconocimiento facial. La selección usa la detección reciente más cercana al centro elegido y conserva su ID.

Pan/tilt simulados: zona muerta de 6 %, velocidad limitada a 20 °/s, pan −40..40°, tilt −20..35°. Al perder el objetivo se espera y vuelve gradualmente a neutral. Son límites de simulación, pendientes de calibración mecánica. Ninguna salida llega a servos.

## Pruebas reales

Imagen oficial `assets/dog.jpg`: detectó perro, bicicleta y coche; 153–199 ms en tres ejecuciones iniciales. OV5647 a 640×480: detectó una persona en ocho capturas consecutivas, confianza 69–83 %, aproximadamente 30 FPS vídeo y 159–181 ms por inferencia.

La comparación de perfiles de 60 segundos cada uno está en `docs/progress.md` y se reproduce con `scripts/benchmark_vision.py`. Solo guarda métricas JSON, nunca imágenes. Un saludo real todavía no se ha implementado ni probado.
