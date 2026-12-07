"""Un worker de inferencia, un frame pendiente y resultados con caducidad."""
from collections import deque
from copy import deepcopy
import os
from pathlib import Path
import threading
import time

from .detector import COCO_LABELS
from .yolox import YoloXDetector
from .tracking import SimulatedHeadTracker, TemporalIds

# SEGUIMIENTO no limita la tasa: medido ~6,4 FPS solo personas y ~5,2 FPS con manos (2 hilos, Pi 4).
PROFILES = {'ECO': (.7, 416), 'BALANCED': (1.5, 416), 'PERFORMANCE': (3., 416), 'SEGUIMIENTO': (12., 416)}
DEFAULT_CLASSES = ['person', 'chair', 'dining table', 'bottle', 'backpack', 'cell phone', 'tv']


def system_metrics():
    import psutil
    temperature = None
    try:
        temperature = float(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000
    except (OSError, ValueError):
        pass
    return {'cpu_percent': psutil.cpu_percent(),
            'memory_mb': round(psutil.Process().memory_info().rss / 1048576, 1),
            'temperature_c': temperature}


class VisionService:
    def __init__(self, camera, model_path=None, detector_factory=YoloXDetector):
        self.camera = camera
        self.model_path = Path(model_path or os.getenv('HEXAVISION_MODEL',
            Path(__file__).resolve().parents[3] / 'models/yolox_nano.onnx'))
        self._factory = detector_factory
        self.profile, self.confidence, self.classes = 'ECO', .35, DEFAULT_CLASSES.copy()
        self.enabled, self.error = False, None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._lifecycle = threading.Lock()
        self._revision = 0
        self._detections = []
        self._last_detection = 0.
        self._frame_size = None
        self._frame_id = 0
        self._latencies = deque(maxlen=60)
        self._marks = deque(maxlen=90)
        self._stages = deque(maxlen=60)
        self._metrics = {}
        self._processed = self._skipped = 0
        self._loading = False
        self._input_size = None
        self.tracker = SimulatedHeadTracker()
        self._identities = TemporalIds()

    def start(self):
        with self._lifecycle:
            if self._thread and self._thread.is_alive():
                return self.status()
            with self._lock:
                if not self.camera.status().get('available'):
                    self.error = 'Enciende primero la cámara CSI'
                    return self.status()
                if not self.model_path.is_file():
                    self.error = f'Falta el modelo ONNX: {self.model_path}'
                    return self.status()
                self.error = None
                self.enabled = self._loading = True
                self._detections = []
                self._marks.clear(); self._latencies.clear()
                self._processed = self._skipped = 0
                self._stop.clear()
                self._thread = threading.Thread(target=self._run, name='hexavision-inference', daemon=True)
                self._thread.start()
            return self.status()

    def _run(self):
        last_frame = 0
        try:
            # Solo este hilo crea, usa y libera el modelo; la API nunca lo sustituye en vuelo.
            detector = self._factory(self.model_path, input_size=416, threads=2)
            with self._lock:
                self._loading = False
                self._input_size = detector.input_size
            while not self._stop.is_set():
                cycle = time.monotonic()
                if not self.camera.status().get('available'):
                    raise RuntimeError('Cámara detenida o fallida; vuelve a activar la IA tras recuperarla')
                result = self.camera.latest_frame(last_frame, .5)
                if result is None:
                    self._stop.wait(.05)
                    continue
                frame_id, frame = result
                captured = self.camera.frame_timestamp(frame_id)
                # Una reconfiguración puede invalidar el frame antes de consumirlo.
                if captured is None:
                    continue
                self._skipped += max(0, frame_id - last_frame - 1) if last_frame else 0
                last_frame = frame_id
                with self._lock:
                    rate, _ = PROFILES[self.profile]
                    revision, confidence, classes = self._revision, self.confidence, self.classes.copy()
                metrics = system_metrics()
                temp = metrics['temperature_c']
                if temp is not None and temp >= 82:
                    raise RuntimeError(f'Protección térmica: {temp:.1f} °C. Vídeo independiente; IA detenida')
                if temp is not None and temp >= 75:
                    rate = min(rate, PROFILES['ECO'][0])
                waited = (time.monotonic() - cycle) * 1000
                detections, elapsed = detector.detect(frame, confidence=confidence, classes=classes)
                with self._lock:
                    if self._stop.is_set(): break
                    if revision != self._revision: continue
                    if not self.camera.status().get('available'): break
                    self._identities.assign(detections, (frame.shape[1], frame.shape[0]))
                    self._detections = detections
                    self._last_detection = captured
                    self._frame_size = [frame.shape[1], frame.shape[0]]
                    self._frame_id = frame_id
                    self._latencies.append(elapsed)
                    self._marks.append(time.monotonic())
                    self._stages.append((waited, elapsed, (time.monotonic() - captured) * 1000))
                    self._metrics = metrics
                    self._processed += 1
                    self.tracker.update(detections, tuple(self._frame_size))
                self._stop.wait(max(0, 1/rate - (time.monotonic()-cycle)))
        except Exception as exc:
            with self._lock:
                self.error = f'{type(exc).__name__}: {exc}'
        finally:
            with self._lock:
                self.enabled = self._loading = False
                self._detections = []
                self.tracker.stop()

    def configure(self, *, profile, confidence, classes):
        if profile not in PROFILES: raise ValueError('Perfil desconocido')
        if not .1 <= confidence <= .95: raise ValueError('Confianza fuera de rango')
        if set(classes) - set(COCO_LABELS): raise ValueError('Clases COCO desconocidas')
        with self._lock:
            self.profile, self.confidence, self.classes = profile, confidence, list(dict.fromkeys(classes))
            self._revision += 1
            self._detections = []
            self.tracker.stop()
        return self.status()

    def stop(self):
        with self._lifecycle:
            self._stop.set()
            thread = self._thread
            if thread and thread.is_alive(): thread.join(timeout=5)
            with self._lock:
                self.enabled = False
                self._detections = []
                self.tracker.stop()
                if thread and thread.is_alive():
                    self.error = 'Inferencia aún terminando; no se abrirá otro worker'
                else:
                    self._thread = None
        return self.status()

    def select_target(self, target_class, center):
        with self._lock:
            state = self.status()
            candidates = [d for d in state['detections'] if d['class'] == target_class]
            if not candidates: raise ValueError('No hay detecciones recientes de esa clase')
            chosen = min(candidates, key=lambda d: (d['center']['x']-center['x'])**2 + (d['center']['y']-center['y'])**2)
            self.tracker.select(target_class, chosen['center'], tuple(self._frame_size), chosen.get('id'))
        return self.status()

    def stop_tracking(self):
        with self._lock: self.tracker.stop()
        return self.status()

    def status(self):
        with self._lock:
            age = time.monotonic()-self._last_detection if self._last_detection else None
            fresh = self.enabled and self.camera.status().get('available') and age is not None and age < 2
            detections = deepcopy(self._detections) if fresh else []
            fps = sustained = 0.
            now = time.monotonic()
            recent = [m for m in self._marks if now - m <= 3]
            if fresh and len(self._marks) > 1:
                window = list(self._marks)[-30:]
                fps = (len(window)-1)/(window[-1]-window[0])
            if fresh and len(recent) > 1:
                sustained = len(recent) / 3 if now - self._marks[0] >= 3 else (len(recent)-1)/max(1e-6, recent[-1]-recent[0])
            stages = list(self._stages)
            return {'enabled': self.enabled, 'available': self.enabled and not self.error and not self._loading,
                'loading': self._loading, 'error': self.error, 'profile': self.profile,
                'confidence': self.confidence, 'classes': self.classes.copy(), 'detections': detections,
                'people_count': sum(d['class']=='person' for d in detections), 'fps': round(fps,2),
                'latency_ms': round(self._latencies[-1],1) if self._latencies else None,
                'latency_mean_ms': round(sum(self._latencies)/len(self._latencies),1) if self._latencies else None,
                'latency_max_ms': round(max(self._latencies),1) if self._latencies else None,
                'age_seconds': round(age,3) if age is not None else None, 'frame_id': self._frame_id,
                'frame_size': self._frame_size, 'metrics': self._metrics.copy(), 'input_size': self._input_size,
                'processed_frames': self._processed, 'skipped_frames': self._skipped,
                'fps_sustained': round(sustained, 2),
                'stages_ms': {'frame_wait': round(sum(x[0] for x in stages)/len(stages), 1) if stages else None,
                              'inference': round(sum(x[1] for x in stages)/len(stages), 1) if stages else None,
                              'capture_to_result': round(sum(x[2] for x in stages)/len(stages), 1) if stages else None},
                'model': 'YOLOX Nano', 'backend': 'ONNX Runtime CPU', 'head_target': self.tracker.status(),
                'hardware': 'REAL_CAMERA_SIMULATED_ACTUATORS'}
