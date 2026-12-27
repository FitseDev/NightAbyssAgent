"""Conservative whistle-gesture detector for NightAbyssAgent wake.

It does not record or store audio. A wake requires a sustained, loud-enough,
narrow-band tone in the human-whistle frequency range with a stable pitch.
A release interval and cooldown prevent a held whistle from waking repeatedly.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
from collections import deque

import numpy as np


@dataclass(frozen=True)
class WhistleFeatures:
    rms: float
    frequency: float
    tonal_ratio: float
    prominence: float
    band_energy_ratio: float


class WhistleDetector:
    def __init__(
        self,
        sample_rate: int = 48_000,
        hop_samples: int = 1024,
        window_samples: int = 2048,
        min_rms: float | None = None,
        min_frequency: float | None = None,
        max_frequency: float | None = None,
        min_tonal_ratio: float | None = None,
        min_prominence: float | None = None,
        sustain_seconds: float | None = None,
        cooldown: float | None = None,
        release_seconds: float = 0.24,
    ) -> None:
        if sample_rate <= 0 or hop_samples <= 0 or window_samples < hop_samples:
            raise ValueError("Invalid sample/window configuration")
        self.sample_rate = int(sample_rate)
        self.hop_samples = int(hop_samples)
        self.window_samples = int(window_samples)
        self.min_rms = float(min_rms if min_rms is not None else os.getenv("NIGHTABYSS_WHISTLE_MIN_RMS", "0.012"))
        self.min_frequency = float(min_frequency if min_frequency is not None else os.getenv("NIGHTABYSS_WHISTLE_MIN_HZ", "900"))
        self.max_frequency = float(max_frequency if max_frequency is not None else os.getenv("NIGHTABYSS_WHISTLE_MAX_HZ", "3500"))
        self.min_tonal_ratio = float(min_tonal_ratio if min_tonal_ratio is not None else os.getenv("NIGHTABYSS_WHISTLE_TONAL_RATIO", "0.42"))
        self.min_prominence = float(min_prominence if min_prominence is not None else os.getenv("NIGHTABYSS_WHISTLE_PROMINENCE", "8.0"))
        self.min_band_energy_ratio = float(os.getenv("NIGHTABYSS_WHISTLE_BAND_ENERGY_RATIO", "0.55"))
        sustain = float(sustain_seconds if sustain_seconds is not None else os.getenv("NIGHTABYSS_WHISTLE_SUSTAIN", "0.36"))
        self.cooldown = float(cooldown if cooldown is not None else os.getenv("NIGHTABYSS_WHISTLE_COOLDOWN", "4.0"))
        self.release_frames_required = max(1, math.ceil(release_seconds * self.sample_rate / self.hop_samples))
        self.frames_required = max(1, math.ceil(sustain * self.sample_rate / self.hop_samples))
        self.buffer = np.zeros(self.window_samples, dtype=np.float32)
        self.buffer_filled = False
        self.samples_seen = 0
        self.consecutive_frames = 0
        self.last_frequency: float | None = None
        self.last_trigger_at = float("-inf")
        self.last_features: WhistleFeatures | None = None
        self.last_rejection = ""
        self.last_candidate_reported = False
        self.trigger_latched = False
        self.release_frames = 0

    def _features(self, samples: np.ndarray) -> WhistleFeatures | None:
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size != self.window_samples or not np.isfinite(x).all():
            return None
        x = x - float(np.mean(x))
        rms = float(np.sqrt(np.mean(x * x, dtype=np.float64)))
        if rms <= 1e-8:
            return WhistleFeatures(rms, 0.0, 0.0, 0.0, 0.0)
        windowed = x * np.hanning(x.size).astype(np.float32)
        spectrum = np.fft.rfft(windowed)
        power = spectrum.real * spectrum.real + spectrum.imag * spectrum.imag
        freqs = np.fft.rfftfreq(x.size, d=1.0 / self.sample_rate)
        band = np.flatnonzero((freqs >= self.min_frequency) & (freqs <= self.max_frequency))
        if band.size < 8:
            return None
        band_power = power[band]
        total = float(np.sum(band_power)) + 1e-12
        full_spectrum_power = float(np.sum(power[1:])) + 1e-12  # ignore DC
        band_energy_ratio = total / full_spectrum_power
        local_peak_index = int(np.argmax(band_power))
        peak_bin = int(band[local_peak_index])
        lo, hi = max(0, peak_bin - 2), min(power.size, peak_bin + 3)
        tonal_ratio = float(np.sum(power[lo:hi]) / total)
        median = float(np.median(band_power)) + 1e-12
        prominence = float(power[peak_bin] / median)
        return WhistleFeatures(rms, float(freqs[peak_bin]), tonal_ratio, prominence, band_energy_ratio)

    def _tone_like(self, features: WhistleFeatures) -> bool:
        self.last_rejection = ""
        if features.rms < self.min_rms:
            self.last_rejection = "quiet"
        elif not self.min_frequency <= features.frequency <= self.max_frequency:
            self.last_rejection = "frequency"
        elif features.tonal_ratio < self.min_tonal_ratio:
            self.last_rejection = "not-tonal"
        elif features.prominence < self.min_prominence:
            self.last_rejection = "weak-tone"
        elif features.band_energy_ratio < self.min_band_energy_ratio:
            self.last_rejection = "energy-outside-whistle-band"
        return not self.last_rejection

    def process_chunk(self, samples: np.ndarray, now: float) -> str | None:
        """Return 'candidate' once a whistle-like tone starts, 'wake' after sustain."""
        chunk = np.asarray(samples, dtype=np.float32).reshape(-1)
        if chunk.size != self.hop_samples:
            raise ValueError(f"Expected {self.hop_samples} samples, got {chunk.size}")
        self.buffer[:-chunk.size] = self.buffer[chunk.size:]
        self.buffer[-chunk.size:] = chunk
        self.samples_seen = min(self.window_samples, self.samples_seen + chunk.size)
        if self.samples_seen < self.window_samples:
            return None
        self.buffer_filled = True
        f = self._features(self.buffer)
        self.last_features = f
        if f is None:
            self._reset_candidate()
            return None
        tone_like = self._tone_like(f)

        if self.trigger_latched:
            if tone_like:
                self.release_frames = 0
            else:
                self.release_frames += 1
                if self.release_frames >= self.release_frames_required:
                    self.trigger_latched = False
                    self.release_frames = 0
                    self._reset_candidate()
            return None

        if not tone_like:
            self._reset_candidate()
            return None

        # Whistle pitch should remain reasonably steady. Abrupt unrelated tones reset
        # the timer instead of building on a previous candidate.
        if self.last_frequency is not None and abs(f.frequency - self.last_frequency) > 320:
            self.consecutive_frames = 1
            event = "candidate"
            self.last_candidate_reported = True
        else:
            self.consecutive_frames += 1
            event = None
            if not self.last_candidate_reported:
                event = "candidate"
                self.last_candidate_reported = True
        self.last_frequency = f.frequency

        if self.consecutive_frames < self.frames_required:
            return event

        if now - self.last_trigger_at < self.cooldown:
            self._reset_candidate()
            return None

        self.last_trigger_at = now
        self.trigger_latched = True
        self.release_frames = 0
        self._reset_candidate()
        return "wake"

    def _reset_candidate(self) -> None:
        self.consecutive_frames = 0
        self.last_frequency = None
        self.last_candidate_reported = False

