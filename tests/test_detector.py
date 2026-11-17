import unittest

import numpy as np

from app.vision.detector import COCO_LABELS, Letterbox, decode_yolov8

class DetectorDecodeTests(unittest.TestCase):
    def test_decodes_coco_labels_and_original_coordinates(self):
        output = np.zeros((1, 84, 2), dtype=np.float32)
        output[0, :4, 0] = [160, 160, 80, 100]
        output[0, 4 + 0, 0] = .91
        output[0, :4, 1] = [60, 70, 30, 40]
        output[0, 4 + 56, 1] = .83
        found = decode_yolov8(output, image_width=320, image_height=320,
                              transform=Letterbox(1, 0, 0), confidence=.5)
        by_name = {item["class"]: item for item in found}
        self.assertEqual(set(by_name), {"person", "chair"})
        self.assertEqual(by_name["person"]["box"], {"x": 120, "y": 110, "width": 80, "height": 100})
        self.assertEqual(by_name["person"]["center"], {"x": 160, "y": 160})

    def test_applies_confidence_and_selected_classes(self):
        output = np.zeros((1, 84, 2), dtype=np.float32)
        output[0, :4, :] = [[160, 50], [160, 50], [40, 20], [40, 20]]
        output[0, 4 + 0, 0] = .8
        output[0, 4 + 56, 1] = .7
        found = decode_yolov8(output, image_width=320, image_height=320,
                              transform=Letterbox(1, 0, 0), confidence=.6, classes=["chair"])
        self.assertEqual([item["class"] for item in found], ["chair"])

if __name__ == "__main__": unittest.main()
