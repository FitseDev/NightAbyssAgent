import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from snap_detector import SnapDetector


def impulse_frame(amplitude=0.8, seed=7):
    rng = np.random.default_rng(seed)
    frame = np.zeros(240, dtype=np.float32)
    # Short broadband transient simulates the sharp acoustic impulse of a snap.
    frame[90:100] = rng.uniform(-amplitude, amplitude, 10).astype(np.float32)
    return frame


def sustained_tone(amplitude=0.9, hz=900, phase=0.0):
    n = np.arange(240)
    return (amplitude * np.sin(2 * np.pi * hz * n / 48000 + phase)).astype(np.float32)


class SnapDetectorTests(unittest.TestCase):
    def detector(self):
        return SnapDetector(sample_rate=48000, verbose=False)

    def test_sustained_tone_is_not_snap(self):
        d = self.detector()
        for i in range(30):
            self.assertIsNone(d.process_frame(sustained_tone(), i * 0.005))

    def test_one_snap_never_wakes(self):
        d = self.detector()
        self.assertEqual(d.process_frame(impulse_frame(), 1.0), "first")
        for i in range(1, 40):
            d.process_frame(np.zeros(240, dtype=np.float32), 1.0 + i * 0.005)
        self.assertIsNone(d.process_frame(sustained_tone(), 1.3))

    def test_two_matched_snap_impulses_in_window_wake(self):
        d = self.detector()
        first = d.process_frame(impulse_frame(0.82, 7), 1.0)
        second = d.process_frame(impulse_frame(0.74, 8), 1.32)
        self.assertEqual(first, "first")
        self.assertEqual(second, "double")

    def test_unmatched_pair_does_not_wake(self):
        d = self.detector()
        self.assertEqual(d.process_frame(impulse_frame(0.85, 7), 1.0), "first")
        # A different second impulse is an unrelated transient and begins a new candidate.
        self.assertEqual(d.process_frame(impulse_frame(0.85, 99), 1.32), "first")

    def test_pair_too_fast_is_rejected(self):
        d = self.detector()
        self.assertEqual(d.process_frame(impulse_frame(0.82, 7), 1.0), "first")
        self.assertIsNone(d.process_frame(impulse_frame(0.78, 8), 1.08))

    def test_pair_too_slow_does_not_wake(self):
        d = self.detector()
        self.assertEqual(d.process_frame(impulse_frame(0.82, 7), 1.0), "first")
        self.assertEqual(d.process_frame(impulse_frame(0.78, 8), 1.9), "first")

    def test_cooldown_blocks_repeated_wakes(self):
        d = self.detector()
        self.assertEqual(d.process_frame(impulse_frame(0.82, 7), 1.0), "first")
        self.assertEqual(d.process_frame(impulse_frame(0.78, 8), 1.32), "double")
        self.assertIsNone(d.process_frame(impulse_frame(0.82, 7), 2.1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
