import unittest

from app.vision.tracking import SimulatedHeadTracker

class SimulatedTrackingTests(unittest.TestCase):
    def test_tracks_center_and_limits_simulated_head_angles(self):
        tracker = SimulatedHeadTracker()
        tracker.select("person", {"x": 320, "y": 240}, (640, 480))
        tracker.update([{"class":"person", "center":{"x":110, "y":330}}], (640,480))
        state = tracker.status()
        self.assertEqual(state["state"], "TRACKING")
        self.assertLessEqual(abs(state["pan_deg"]), 40)
        self.assertGreaterEqual(state["tilt_deg"], -20)
        self.assertLessEqual(state["tilt_deg"], 35)
        self.assertEqual(state["actuators"], "SIMULATED")

    def test_marks_missing_target_without_actuating(self):
        tracker = SimulatedHeadTracker()
        tracker.select("person", {"x": 200, "y": 200}, (640, 480))
        tracker.update([], (640,480))
        self.assertEqual(tracker.status()["state"], "TARGET_LOST")
        self.assertTrue(tracker.status()["enabled"])

if __name__ == "__main__": unittest.main()
