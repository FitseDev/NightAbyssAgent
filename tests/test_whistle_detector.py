from __future__ import annotations
import unittest
import numpy as np
from whistle_detector import WhistleDetector

SR = 48000
HOP = 1024

def feed(detector, signal, start=0.0):
    events=[]
    time=start
    for pos in range(0, len(signal) - HOP + 1, HOP):
        event=detector.process_chunk(signal[pos:pos+HOP], time)
        if event: events.append(event)
        time += HOP / SR
    return events

class WhistleDetectorTests(unittest.TestCase):
    def test_sustained_whistle_wakes_once(self):
        t=np.arange(int(0.8*SR))/SR
        sig=(0.09*np.sin(2*np.pi*(1850+25*np.sin(2*np.pi*1.2*t))*t)).astype(np.float32)
        d=WhistleDetector(sample_rate=SR, hop_samples=HOP, min_rms=0.01, sustain_seconds=0.32, cooldown=0.0)
        events=feed(d,sig)
        self.assertEqual(events.count("wake"),1,events)

    def test_white_noise_does_not_wake(self):
        rng=np.random.default_rng(42)
        sig=(0.18*rng.normal(0,1,int(1.5*SR))).astype(np.float32)
        d=WhistleDetector(sample_rate=SR, hop_samples=HOP, min_rms=0.01, sustain_seconds=0.32, cooldown=0.0)
        self.assertNotIn("wake",feed(d,sig))

    def test_short_whistle_does_not_wake(self):
        t=np.arange(int(0.12*SR))/SR
        whistle=0.12*np.sin(2*np.pi*1800*t)
        sig=np.zeros(int(0.7*SR),np.float32)
        sig[int(0.12*SR):int(0.12*SR)+len(whistle)]=whistle.astype(np.float32)
        d=WhistleDetector(sample_rate=SR, hop_samples=HOP, min_rms=0.01, sustain_seconds=0.32, cooldown=0.0)
        self.assertNotIn("wake",feed(d,sig))

    def test_low_frequency_tone_does_not_wake(self):
        t=np.arange(int(1.0*SR))/SR
        sig=(0.10*np.sin(2*np.pi*220*t)).astype(np.float32)
        d=WhistleDetector(sample_rate=SR, hop_samples=HOP, min_rms=0.01, sustain_seconds=0.32, cooldown=0.0)
        self.assertNotIn("wake",feed(d,sig))

    def test_trigger_requires_release_before_rearming(self):
        t=np.arange(int(1.0*SR))/SR
        tone=(0.10*np.sin(2*np.pi*1700*t)).astype(np.float32)
        d=WhistleDetector(sample_rate=SR, hop_samples=HOP, min_rms=0.01, sustain_seconds=0.25, cooldown=0.0)
        events=feed(d,tone)
        self.assertEqual(events.count("wake"),1,events)

if __name__ == "__main__":
    unittest.main()
