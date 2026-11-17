import tempfile
import unittest
from pathlib import Path

from app.vision.worker import VisionService

class CameraOff:
    def status(self): return {"available": False, "fps": 0}

class VisionWorkerTests(unittest.TestCase):
    def test_missing_camera_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "model.onnx"; model.write_bytes(b"test")
            svc = VisionService(CameraOff(), model)
            state = svc.start()
            self.assertFalse(state["enabled"])
            self.assertIn("Enciende primero", state["error"])

    def test_missing_model_does_not_claim_inference(self):
        class CameraOn:
            def status(self): return {"available": True, "fps": 25}
        svc = VisionService(CameraOn(), "/not/a/real/model.onnx")
        state = svc.start()
        self.assertFalse(state["enabled"])
        self.assertEqual(state["fps"], 0)
        self.assertIn("Falta el modelo", state["error"])

    def test_rejects_non_coco_class(self):
        svc = VisionService(CameraOff(), "/unused")
        with self.assertRaises(ValueError):
            svc.configure(profile="BALANCED", confidence=.4, classes=["invented class"])

if __name__ == "__main__": unittest.main()
