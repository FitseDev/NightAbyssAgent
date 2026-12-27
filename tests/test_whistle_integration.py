from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

class WhistleIntegrationContract(unittest.TestCase):
    def test_listener_uses_whistle_detector_and_wake_api(self):
        s=(ROOT/"whistle_listener.py").read_text()
        self.assertIn("from whistle_detector import WhistleDetector",s)
        self.assertIn("/api/wake-state",s)
        self.assertIn("/api/wake-signal",s)
        self.assertIn("/voice?wake=1",s)
        self.assertIn("google-chrome-stable",s)
        self.assertNotIn("xdg-open",s)
    def test_systemd_uses_whistle_listener(self):
        s=(ROOT/"systemd"/"nightabyss-whistle.service").read_text()
        self.assertIn("whistle_listener.py",s)
        self.assertIn("NIGHTABYSS_WHISTLE_MIN_HZ",s)
