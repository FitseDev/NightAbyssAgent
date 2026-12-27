"""Conservative double-finger-snap detector for NightAbyssAgent wake.

A wake requires two sharp, broadband impulses with similar acoustic features in
an intentionally short cadence window. Sustained sounds, ordinary speech energy,
and low-frequency thumps are rejected. No audio is recorded or stored.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SnapFeatures:
    peak: float
    rms: float
    crest: float
    high_ratio: float


class SnapDetector:
    """Classify short audio frames and recognize a matched double-snap gesture."""

    def __init__(
        self,
        sample_rate: int = 48_000,
        min_peak: float | None = None,
        min_rms: float | None = None,
        min_crest: float | None = None,
        min_high_ratio: float | None = None,
        min_snr: float = 3.5,
        min_gap: float = 0.18,
        max_gap: float = 0.62,
        refractory: float = 0.075,
        cooldown: float = 4.5,
        verbose: bool | None = None,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.min_peak = float(min_peak if min_peak is not None else os.getenv("NIGHTABYSS_SNAP_MIN_PEAK", "0.32"))
        self.min_rms = float(min_rms if min_rms is not None else os.getenv("NIGHTABYSS_SNAP_MIN_RMS", "0.035"))
        self.min_crest = float(min_crest if min_crest is not None else os.getenv("NIGHTABYSS_SNAP_MIN_CREST", "3.2"))
        self.min_high_ratio = float(min_high_ratio if min_high_ratio is not None else os.getenv("NIGHTABYSS_SNAP_MIN_HIGH_RATIO", "0.32"))
        self.min_snr = float(min_snr)
        self.min_gap = float(min_gap)
        self.max_gap = float(max_gap)
        self.refractory = float(refractory)
        self.cooldown = float(cooldown)
        self.verbose = (os.getenv("NIGHTABYSS_SNAP_VERBOSE", "0") == "1") if verbose is None else bool(verbose)
        self.noise_rms = 0.006
        self.last_candidate_at = float("-inf")
        self.first_snap: tuple[float, SnapFeatures] | None = None
        self.last_trigger_at = float("-inf")
        self.last_features: SnapFeatures | None = None
        self.last_rejection = ""

    def _features(self, samples: np.ndarray) -> SnapFeatures | None:
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size < 64 or not np.isfinite(x).all():
            return None
        x = x - float(np.mean(x))
        rms = float(np.sqrt(np.mean(x * x, dtype=np.float64)))
        peak = float(np.max(np.abs(x)))
        crest = peak / max(rms, 1e-7)
        spectrum = np.fft.rfft(x)
        power = spectrum.real * spectrum.real + spectrum.imag * spectrum.imag
        if power.size < 3:
            high_ratio = 0.0
        else:
            freqs = np.fft.rfftfreq(x.size, d=1.0 / self.sample_rate)
            total = float(np.sum(power[1:])) + 1e-12  # ignore DC
            high_ratio = float(np.sum(power[freqs >= 2500.0]) / total)
        return SnapFeatures(peak=peak, rms=rms, crest=crest, high_ratio=high_ratio)

    def _snap_like(self, f: SnapFeatures) -> bool:
        # Adapt the loudness floor to the current room/mic while retaining a hard minimum.
        required_rms = max(self.min_rms, self.noise_rms * self.min_snr)
        self.last_rejection = ""
        if f.peak < self.min_peak:
            self.last_rejection = "peak"
        elif f.rms < required_rms:
            self.last_rejection = "rms/noise"
        elif f.crest < self.min_crest:
            self.last_rejection = "not-impulsive"
        elif f.high_ratio < self.min_high_ratio:
            self.last_rejection = "not-broadband"
        return not self.last_rejection

    @staticmethod
    def _same_gesture(first: SnapFeatures, second: SnapFeatures) -> bool:
        peak_ratio = second.peak / max(first.peak, 1e-6)
        return (
            0.30 <= peak_ratio <= 3.3
            and abs(first.high_ratio - second.high_ratio) <= 0.38
            and abs(first.crest - second.crest) <= 5.0
        )

    def process_frame(self, samples: np.ndarray, now: float) -> str | None:
        """Return 'first' for a snap candidate, 'double' on a confirmed pair, else None."""
        f = self._features(samples)
        self.last_features = f
        if f is None:
            return None

        # Quiet frames slowly track background noise; loud events never raise the floor.
        if f.rms < self.min_rms:
            self.noise_rms = max(0.0015, min(0.04, self.noise_rms * 0.96 + f.rms * 0.04))

        if not self._snap_like(f):
            return None
        if now - self.last_candidate_at < self.refractory:
            return None
        self.last_candidate_at = now

        if now - self.last_trigger_at < self.cooldown:
            self.first_snap = None
            return None

        if self.first_snap is None:
            self.first_snap = (now, f)
            return "first"

        first_at, first_features = self.first_snap
        gap = now - first_at
        if gap > self.max_gap:
            self.first_snap = (now, f)
            return "first"
        if gap < self.min_gap:
            # Too close to be a deliberate double-snap; discard both candidates.
            self.first_snap = None
            return None
        if not self._same_gesture(first_features, f):
            # A mismatched transient doesn't count as snap two; it may begin a new pair.
            self.first_snap = (now, f)
            return "first"

        self.first_snap = None
        self.last_trigger_at = now
        return "double"

    def reset_pair(self) -> None:
        self.first_snap = None
