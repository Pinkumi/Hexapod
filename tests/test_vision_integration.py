import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.vision.worker import VisionService


class Camera:
    def __init__(self):
        self.frame = 0
        self.available = True
    def status(self): return {'available': self.available, 'fps': 30}
    def latest_frame(self, after, timeout):
        self.frame += 1
        return self.frame, np.zeros((48, 64, 3), np.uint8)
    def frame_timestamp(self, frame): return time.monotonic()


class SlowDetector:
    input_size = 416
    entered = threading.Event()
    release = threading.Event()
    def __init__(self, *a, **k): pass
    def detect(self, frame, **kwargs):
        self.entered.set()
        assert self.release.wait(3)
        return [{'class':'person', 'center':{'x':20,'y':20}, 'box':{'x':10,'y':10,'width':20,'height':20}, 'confidence':.9}], 1.


def test_stop_during_inference_does_not_publish_late_results():
    with TemporaryDirectory() as tmp:
        model = Path(tmp)/'test.onnx'; model.write_bytes(b'test fixture, not a real model')
        camera = Camera()
        worker = VisionService(camera, model, SlowDetector)
        SlowDetector.entered.clear(); SlowDetector.release.clear()
        worker.start()
        assert SlowDetector.entered.wait(2)
        # La API de estado responde mientras inferencia está ocupada.
        assert worker.status()['enabled']
        stopper = threading.Thread(target=worker.stop); stopper.start()
        SlowDetector.release.set(); stopper.join(3)
        assert not stopper.is_alive()
        assert not worker.status()['enabled']
        assert worker.status()['detections'] == []
        assert camera.available


def test_api_and_telemetry_without_camera_side_effects():
    with TestClient(app) as client:
        assert client.get('/').status_code == 200
        assert client.get('/static/js/dashboard.js').status_code == 200
        schema = client.get('/openapi.json').json()['paths']
        assert '/api/vision/start' in schema
        assert client.get('/api/camera/status').status_code == 200
        assert client.post('/api/vision/start').status_code == 409
        assert client.get('/stream.mjpg').status_code == 503
        assert client.post('/api/vision/settings', json={'classes':['unicorn']}).status_code == 422
        assert client.post('/api/vision/settings', json={'profile':'ECO','classes':['person']}).status_code == 200
        with client.websocket_connect('/ws/telemetry') as ws:
            state = ws.receive_json()
            assert state['motion']['state'] == 'DESARMADO' and state['motion']['mode'] == 'SIMULACION'
            assert not state['vision']['enabled']
        assert client.post('/api/vision/stop').status_code == 200
        assert client.post('/api/camera/stop').status_code == 200
