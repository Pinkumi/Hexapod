# Tres gestos con MediaPipe/LiteRT

Se conserva el modelo oficial de landmarks MediaPipe ejecutado mediante LiteRT ARM64, sin importar las bibliotecas nativas de MediaPipe incompatibles con esta Pi. El servicio comparte los frames CSI; no abre otra cámara. El dibujo de 21 nodos y el reconocimiento temporal de saludo lateral anterior siguen disponibles.

`robotics/gestures.py` implementa reglas geométricas propias (NO las categorías preentrenadas de Gesture Recognizer):

- OK: pinza pulgar/índice normalizada por ancho de palma, índice flexionado y otros tres dedos extendidos.
- FIST: cuatro dedos recogidos y pulgar próximo a la palma.
- OPEN_PALM: cuatro dedos extendidos, pulgar separado y palma frontal estimada.

La confianza usada procede del resultado del modelo existente y no es una probabilidad calibrada del gesto. Hace falta validación con manos reales, tamaños, oclusiones y ambos lados antes de habilitar actuadores.

OK/palma requieren al menos cuatro frames y 600 ms; puño dos frames y 150 ms. Frames repetidos no incrementan confirmación; huecos >450 ms reinician; resultado >600 ms se considera perdido. Mezcla OK/palma rechazada; puño tiene prioridad. Un OK aislado nunca inicia marcha.

GESTURE_CONTROL debe seleccionarse explícitamente después de armar. OK renueva autorización corta con sensores fiables y patas calibradas; pérdida de mano/cámara cancela avance. Palma detiene, espera amplitud cero y hace saludo simulado cabeza/LED con cooldown 8 s; acaba en IDLE. Fist detiene también autonomía/saludo y no enclava emergencia. Manual conserva control propio; la emergencia tiene prioridad universal.

Saludo de pata: solo vista previa matemática; apoyo físico y estabilidad no verificados. No hay acciones físicas asociadas a los gestos en esta versión.
