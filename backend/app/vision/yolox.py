"""YOLOX Nano oficial: BGR 0..255, padding inferior/derecho y salida sin decode.

Contrato contrastado con demo/ONNXRuntime del proyecto Megvii (Apache-2.0).
No requiere PyTorch ni paquetes de entrenamiento.
"""
from datetime import datetime, timezone
from pathlib import Path
import time

import cv2
import numpy as np

from .detector import COCO_LABELS


class YoloXDetector:
    def __init__(self, model_path, input_size=416, threads=2):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(str(Path(model_path)), options, providers=['CPUExecutionProvider'])
        info = self.session.get_inputs()[0]
        self.input_name = info.name
        # El peso oficial tiene tamaño fijo 416; no anunciar 320 si el grafo no lo admite.
        self.height = info.shape[2] if isinstance(info.shape[2], int) else input_size
        self.width = info.shape[3] if isinstance(info.shape[3], int) else input_size
        self.input_size = self.width
        grids, strides = [], []
        for stride in (8, 16, 32):
            y, x = np.mgrid[:self.height // stride, :self.width // stride]
            grid = np.stack((x, y), axis=-1).reshape(-1, 2)
            grids.append(grid)
            strides.append(np.full((len(grid), 1), stride))
        self.grid = np.concatenate(grids)
        self.strides = np.concatenate(strides)

    def detect(self, frame, *, confidence=.35, classes=None):
        started = time.perf_counter()
        height, width = frame.shape[:2]
        scale = min(self.width / width, self.height / height)
        resized = cv2.resize(frame, (int(width * scale), int(height * scale)))
        padded = np.full((self.height, self.width, 3), 114, np.uint8)
        padded[:resized.shape[0], :resized.shape[1]] = resized
        tensor = np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32)
        rows = self.session.run(None, {self.input_name: tensor})[0][0]
        if rows.shape != (len(self.grid), 85):
            raise ValueError(f'Salida incompatible con YOLOX COCO: {rows.shape}')
        scores = rows[:, 4, None] * rows[:, 5:]
        ids = scores.argmax(axis=1)
        values = scores[np.arange(len(rows)), ids]
        valid = np.isfinite(rows).all(axis=1) & (values >= confidence)
        if classes is not None:
            valid &= np.isin(ids, [i for i, label in enumerate(COCO_LABELS) if label in classes])
        indices = np.flatnonzero(valid)
        centers = (rows[indices, :2] + self.grid[indices]) * self.strides[indices]
        sizes = np.exp(np.clip(rows[indices, 2:4], -20, 20)) * self.strides[indices]
        lower = (centers - sizes / 2) / scale
        upper = (centers + sizes / 2) / scale
        lower = np.clip(lower, [0, 0], [width, height])
        upper = np.clip(upper, [0, 0], [width, height])
        boxes = np.concatenate([lower, upper - lower], axis=1)
        detections = []
        # NMS por clase evita que una persona suprima una silla superpuesta.
        for class_id in np.unique(ids[indices]):
            group = np.flatnonzero((ids[indices] == class_id) & (boxes[:, 2] > 0) & (boxes[:, 3] > 0))
            keep = cv2.dnn.NMSBoxes(boxes[group].tolist(), values[indices[group]].tolist(), confidence, .45)
            for i in np.asarray(keep).reshape(-1):
                local = group[i]
                x, y, w, h = map(float, boxes[local])
                detections.append({'class': COCO_LABELS[class_id], 'confidence': float(values[indices[local]]),
                    'box': dict(x=x, y=y, width=w, height=h), 'center': dict(x=x+w/2, y=y+h/2),
                    'timestamp': datetime.now(timezone.utc).isoformat()})
        return sorted(detections, key=lambda d: -d['confidence'])[:100], (time.perf_counter()-started)*1000
