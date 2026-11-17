"""Adaptador mínimo para el modelo de detección YOLOv8n en ONNX Runtime CPU."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Iterable

COCO_LABELS = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
    "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
)

@dataclass(frozen=True)
class Letterbox:
    scale: float
    pad_x: float
    pad_y: float

def decode_yolov8(
    output, *, image_width: int, image_height: int, transform: Letterbox,
    confidence: float = .35, classes: Iterable[str] | None = None,
) -> list[dict]:
    """Decodifica la salida COCO YOLOv8 (84×N o N×84) a cajas en píxeles fuente."""
    import numpy as np
    rows = np.asarray(output).squeeze()
    if rows.ndim != 2:
        return []
    if rows.shape[0] == 4 + len(COCO_LABELS): rows = rows.T
    if rows.shape[1] < 4 + len(COCO_LABELS):
        return []
    allowed = set(classes) if classes is not None else None
    boxes, scores, class_ids = [], [], []
    for row in rows:
        class_id = int(np.argmax(row[4:4 + len(COCO_LABELS)]))
        score = float(row[4 + class_id])
        label = COCO_LABELS[class_id]
        if score < confidence or (allowed is not None and label not in allowed):
            continue
        cx, cy, width, height = map(float, row[:4])
        x1 = max(0, min(image_width, round((cx - width / 2 - transform.pad_x) / transform.scale)))
        y1 = max(0, min(image_height, round((cy - height / 2 - transform.pad_y) / transform.scale)))
        x2 = max(0, min(image_width, round((cx + width / 2 - transform.pad_x) / transform.scale)))
        y2 = max(0, min(image_height, round((cy + height / 2 - transform.pad_y) / transform.scale)))
        if x2 <= x1 or y2 <= y1: continue
        boxes.append([x1, y1, x2 - x1, y2 - y1]); scores.append(score); class_ids.append(class_id)

    if not boxes: return []
    import cv2
    keep = cv2.dnn.NMSBoxes(boxes, scores, confidence, .45)
    result = []
    for idx in (keep.flatten().tolist() if len(keep) else []):
        x, y, w, h = boxes[idx]
        result.append({"class": COCO_LABELS[class_ids[idx]], "confidence": scores[idx],
                       "box": {"x": x, "y": y, "width": w, "height": h},
                       "center": {"x": x + w / 2, "y": y + h / 2}})
    return result

class YoloOnnxDetector:
    """Modelo local opcional. No descarga pesos ni usa servicios externos."""
    def __init__(self, model_path: str | Path, input_size: int = 320, threads: int = 2) -> None:
        import onnxruntime as ort
        self.model_path = Path(model_path)
        if not self.model_path.is_file(): raise FileNotFoundError(f"No se encontró el modelo ONNX: {self.model_path}")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, threads)); opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(str(self.model_path), sess_options=opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.input_size = input_size

    def detect(self, frame, *, confidence: float, classes: list[str]) -> tuple[list[dict], float]:
        import cv2
        import numpy as np
        height, width = frame.shape[:2]
        scale = min(self.input_size / width, self.input_size / height)
        resized_w, resized_h = round(width * scale), round(height * scale)
        resized = cv2.resize(frame, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
        pad_x, pad_y = (self.input_size - resized_w) / 2, (self.input_size - resized_h) / 2
        canvas = np.full((self.input_size, self.input_size, 3), 114, dtype=np.uint8)
        xoff, yoff = round(pad_x), round(pad_y)
        canvas[yoff:yoff + resized_h, xoff:xoff + resized_w] = resized
        # RGB888 de Picamera2 se expone como BGR en el array de OpenCV.
        tensor = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        tensor = np.transpose(tensor, (2, 0, 1))[None, ...]
        started = time.perf_counter()
        output = self.session.run(None, {self.input_name: tensor})[0]
        elapsed_ms = (time.perf_counter() - started) * 1000
        detections = decode_yolov8(output, image_width=width, image_height=height,
                                   transform=Letterbox(scale, xoff, yoff), confidence=confidence, classes=classes)
        stamp = datetime.now(timezone.utc).isoformat()
        for item in detections: item["timestamp"] = stamp
        return detections, elapsed_ms
