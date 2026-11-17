"""Inferencia latest-frame en un worker acotado e independiente de FastAPI/MJPEG."""
from __future__ import annotations

from collections import deque
import os
from pathlib import Path
import threading
import time
from typing import Any

from .detector import COCO_LABELS, YoloOnnxDetector
from .tracking import SimulatedHeadTracker

PROFILES = {"ECO": (0.7, 320), "BALANCED": (1.5, 320), "PERFORMANCE": (3.0, 416)}
DEFAULT_CLASSES = ["person", "chair", "dining table", "bottle", "backpack"]

def system_metrics() -> dict[str, float | None]:
    """Lee métricas locales sin dependencia obligatoria de psutil."""
    cpu = memory = temperature = None
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
        memory = pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    except (OSError, ValueError, IndexError): pass
    try:
        raw = Path("/sys/class/thermal/thermal_zone0/temp").read_text().strip()
        temperature = float(raw) / 1000 if len(raw) > 3 else float(raw)
    except (OSError, ValueError): pass
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.Process().memory_info().rss / (1024 * 1024)
        temperature = temperature or next((v.current for entries in psutil.sensors_temperatures().values() for v in entries if v.current), None)
    except (ImportError, AttributeError, OSError): pass
    return {"cpu_percent": cpu, "memory_mb": round(memory, 1) if memory is not None else None,
            "temperature_c": round(temperature, 1) if temperature is not None else None}

class VisionService:
    def __init__(self, camera, model_path: str | Path | None = None) -> None:
        self.camera = camera
        project_root = Path(__file__).resolve().parents[3]
        self.model_path = Path(model_path or os.getenv("HEXAVISION_MODEL", project_root / "models/yolov8n.onnx"))
        self.profile = "BALANCED"
        self.confidence = .35
        self.classes = DEFAULT_CLASSES.copy()
        self.enabled = False
        self.error: str | None = None
        self._detector: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._detections: list[dict] = []
        self._infer_fps = 0.0
        self._latency_ms: float | None = None
        self._last_detection = 0.0
        self._marks: deque[float] = deque(maxlen=20)
        self._target_id: str | None = None
        self.tracker = SimulatedHeadTracker()

    def start(self) -> dict:
        with self._lock:
            if self.enabled: return self.status()
            if not self.camera.status().get("available"):
                self.error = "Enciende primero la cámara CSI"
                return self.status()
            if not self.model_path.is_file():
                self.error = f"Falta el modelo ONNX: {self.model_path}"
                return self.status()
            try:
                size = PROFILES[self.profile][1]
                self._detector = YoloOnnxDetector(self.model_path, input_size=size, threads=2)
                self.error = None
                self._stop.clear()
                self.enabled = True
                self._thread = threading.Thread(target=self._run, name="hexavision-inference", daemon=True)
                self._thread.start()
            except Exception as exc:
                self._detector = None
                self.enabled = False
                self.error = f"{type(exc).__name__}: {exc}"
            return self.status()

    def _run(self) -> None:
        last_frame = 0
        next_inference = 0.0
        try:
            while not self._stop.is_set():
                result = self.camera.latest_frame(last_frame, .5)
                if result is None: continue
                frame_id, frame = result
                last_frame = frame_id
                now = time.monotonic()
                rate, _ = PROFILES[self.profile]
                if now < next_inference: continue
                next_inference = now + 1.0 / rate
                detections, elapsed = self._detector.detect(frame, confidence=self.confidence, classes=self.classes)
                finished = time.monotonic()
                metrics = system_metrics()
                if metrics["temperature_c"] is not None and metrics["temperature_c"] >= 85:
                    with self._lock:
                        self.error = f"Inferencia pausada por temperatura crítica ({metrics['temperature_c']:.1f} °C)"
                        self.enabled = False
                        self._detections = []
                    break
                with self._lock:
                    self._detections = detections
                    self.tracker.update(detections, (frame.shape[1], frame.shape[0]))
                    self._last_detection = finished
                    self._latency_ms = round(elapsed, 1)
                    self._marks.append(finished)
                    self._infer_fps = ((len(self._marks)-1)/(self._marks[-1]-self._marks[0])
                                       if len(self._marks) > 1 and self._marks[-1] > self._marks[0] else 0.0)
        except Exception as exc:
            with self._lock:
                self.error = f"Inferencia detenida: {type(exc).__name__}: {exc}"
                self.enabled = False

    def configure(self, *, profile: str, confidence: float, classes: list[str]) -> dict:
        if profile not in PROFILES: raise ValueError("Perfil debe ser ECO, BALANCED o PERFORMANCE")
        if not 0.1 <= confidence <= .95: raise ValueError("Confianza debe estar entre 0.10 y 0.95")
        unknown = set(classes) - set(COCO_LABELS)
        if unknown: raise ValueError(f"Clases COCO desconocidas: {', '.join(sorted(unknown))}")
        with self._lock:
            changed = profile != self.profile
            self.profile, self.confidence, self.classes = profile, confidence, list(dict.fromkeys(classes))
            if changed and self.enabled:
                # El cambio de entrada obliga a reconstruir solo la sesión del detector.
                return self._restart_detector()
            return self.status()

    def _restart_detector(self) -> dict:
        try:
            self._detector = YoloOnnxDetector(self.model_path, input_size=PROFILES[self.profile][1], threads=2)
            self.error = None
        except Exception as exc:
            self.enabled = False; self.error = f"{type(exc).__name__}: {exc}"
        return self.status()

    def stop(self) -> dict:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive(): thread.join(timeout=4)
        with self._lock:
            self.enabled = False; self._thread = None; self._detector = None
            self._detections = []; self._infer_fps = 0.0; self._latency_ms = None; self._last_detection = 0.0
            self.tracker.stop()
            return self.status()

    def select_target(self, target_class: str, center: dict) -> dict:
        with self._lock:
            if not self.enabled: raise ValueError("Activa la visión antes de elegir un objetivo")
            if target_class not in self.classes: raise ValueError("La clase objetivo no está habilitada")
            if self._last_detection and time.monotonic() - self._last_detection >= 2:
                raise ValueError("Las detecciones están desactualizadas")
            candidates = [d for d in self._detections if d["class"] == target_class]
            if not candidates: raise ValueError(f"No hay detecciones actuales de {target_class}")
            chosen = min(candidates, key=lambda d: ((d["center"]["x"]-center["x"])**2 + (d["center"]["y"]-center["y"])**2))
            size = self.camera.status().get("frame_size") or [640, 480]
            width, height = size
            self.tracker.select(target_class, chosen["center"], (width, height))
            return self.status()

    def status(self) -> dict:
        with self._lock:
            age = time.monotonic() - self._last_detection if self._last_detection else None
            detections = self._detections if age is not None and age < 2.0 else []
            now = system_metrics()
            return {"enabled": self.enabled, "available": self.enabled and self.error is None,
                    "profile": self.profile, "confidence": self.confidence, "classes": self.classes.copy(),
                    "detections": detections, "people_count": sum(d["class"] == "person" for d in detections),
                    "fps": round(self._infer_fps, 2), "latency_ms": self._latency_ms,
                    "age_seconds": round(age, 2) if age is not None else None,
                    "camera_fps": self.camera.status().get("fps", 0), "metrics": now,
                    "model": str(self.model_path), "backend": "ONNX Runtime CPU" if self._detector else None,
                    "target_id": self.tracker.target_class if self.tracker.enabled else None,
                    "head_target": self.tracker.status(), "error": self.error,
                    "hardware": "REAL_CAMERA_SIMULATED_ACTUATORS"}

vision = None
