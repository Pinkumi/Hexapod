"""Captura CSI compartida. La cámara es opcional y jamás bloquea el servidor."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

@dataclass
class CameraSettings:
    width: int = 640
    height: int = 480
    quality: int = 75
    rotation: int = 0

class CameraService:
    """Una instancia Picamera2 y un único worker; consumidores leen el último JPEG."""
    def __init__(self) -> None:
        self.settings = CameraSettings()
        self._camera: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Condition()
        self._jpeg: bytes | None = None
        self._frame: Any = None
        self._error: str | None = None
        self._frames = 0
        self._frame_time = 0.0
        self._fps = 0.0
        self._started = False
        self._lifecycle = threading.RLock()
        # JPEG solo si alguien mira el vídeo: sin espectadores libera ~9 % de un núcleo para la IA.
        self._last_viewer = 0.0

    def status(self) -> dict:
        frame_size = ([int(self._frame.shape[1]), int(self._frame.shape[0])] if self._frame is not None else None)
        return {"enabled": self._started, "available": self._started and self._error is None,
                "fps": round(self._fps, 1), "resolution": [self.settings.width, self.settings.height],
                "frame_size": frame_size, "quality": self.settings.quality, "error": self._error, "hardware": "CSI"}

    def start(self) -> dict:
        with self._lifecycle:
            if self._started: return self.status()
            try:
                from picamera2 import Picamera2
                cam = Picamera2()
                cfg = cam.create_video_configuration(main={"size": (self.settings.width, self.settings.height), "format": "RGB888"}, buffer_count=4)
                cam.configure(cfg)
                cam.start()
                self._camera, self._error, self._started = cam, None, True
                self._jpeg = None
                self._stop.clear()
                self._thread = threading.Thread(target=self._capture, name="hexavision-camera", daemon=True)
                self._thread.start()
            except Exception as exc:
                self._error = f"{type(exc).__name__}: {exc}"
                self._camera = None
                self._started = False
            return self.status()

    def _capture(self) -> None:
        try:
            import cv2
            import numpy as np
            marks: list[float] = []
            while not self._stop.is_set():
                frame = self._camera.capture_array()
                if self.settings.rotation:
                    frame = np.rot90(frame, k=(self.settings.rotation // 90) % 4).copy()
                now = time.monotonic()
                encoded = None
                if now - self._last_viewer < 2.0:
                    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.settings.quality])
                    if not ok: continue
                marks.append(now); marks = marks[-30:]
                self._fps = (len(marks)-1)/(marks[-1]-marks[0]) if len(marks)>1 and marks[-1]>marks[0] else 0
                with self._lock:
                    # El worker de visión consume el mismo frame capturado; nunca abre otra cámara.
                    self._frame_time = now
                    self._jpeg = encoded.tobytes() if encoded is not None else None
                    self._frame = frame; self._frames += 1; self._lock.notify_all()
        except Exception as exc:
            self._error = f"Captura fallida: {type(exc).__name__}: {exc}"
            with self._lock: self._lock.notify_all()

    def latest(self, after_frame: int = 0, timeout: float = 2.0) -> tuple[int, bytes] | None:
        self._last_viewer = time.monotonic()
        with self._lock:
            if self._frames <= after_frame:
                self._lock.wait_for(lambda: self._frames > after_frame or not self._started, timeout)
            if self._jpeg is None or self._frames <= after_frame: return None
            return self._frames, self._jpeg

    def latest_frame(self, after_frame: int = 0, timeout: float = 1.0):
        """Devuelve el fotograma más reciente compartido, descartando los intermedios."""
        with self._lock:
            if self._frames <= after_frame:
                self._lock.wait_for(lambda: self._frames > after_frame or not self._started, timeout)
            if self._frame is None or self._frames <= after_frame: return None
            return self._frames, self._frame

    def configure(self, width: int, height: int, quality: int, rotation: int) -> dict:
        if (width, height) not in ((640,480),(1296,972),(1920,1080)): raise ValueError("Resolución no permitida")
        if rotation not in (0, 90, 180, 270): raise ValueError("Rotación debe ser 0/90/180/270")
        with self._lifecycle:
            self.settings = CameraSettings(width, height, max(30,min(95,quality)),rotation)
            if self._started:
                self.stop(); return self.start()
            return self.status()

    def frame_timestamp(self, frame_id: int) -> float | None:
        with self._lock:
            return self._frame_time if frame_id == self._frames and self._frame is not None else None

    def stop(self) -> dict:
        with self._lifecycle:
            self._stop.set()
            if self._thread and self._thread.is_alive(): self._thread.join(timeout=3)
            self._thread = None
            if self._camera is not None:
                try: self._camera.stop(); self._camera.close()
                except Exception as exc: self._error = f"Cierre fallido: {exc}"
            self._camera = None; self._started = False
            with self._lock: self._jpeg = None; self._frame = None; self._lock.notify_all()
            return self.status()

camera = CameraService()
