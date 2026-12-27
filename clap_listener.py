#!/usr/bin/env python3
"""Background double-finger-snap listener that wakes NightAbyssAgent in Google Chrome."""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import sounddevice as sd

import paths
from snap_detector import SnapDetector

BASE_DIR = Path(__file__).resolve().parent
paths.load_env()
PORT = int(os.getenv("NIGHTABYSS_PORT", "8765"))
URL = f"http://127.0.0.1:{PORT}/voice?wake=1"
_clap_device = os.getenv("NIGHTABYSS_CLAP_DEVICE", "").strip()
DEVICE = int(_clap_device) if _clap_device else None  # None = system default input
SAMPLE_RATE = int(os.getenv("NIGHTABYSS_CLAP_SAMPLE_RATE", "48000"))
FRAME_SAMPLES = int(os.getenv("NIGHTABYSS_SNAP_FRAME_SAMPLES", "240"))  # 5 ms @ 48 kHz
WAKE_COOLDOWN = float(os.getenv("NIGHTABYSS_WAKE_COOLDOWN", "5.0"))
SERVER_WAIT_SECONDS = 15.0

wake_events: queue.Queue[None] = queue.Queue(maxsize=1)
status_events: queue.Queue[str] = queue.Queue(maxsize=12)
state_lock = threading.Lock()
last_wake_at = float("-inf")
starting_server = False
detector = SnapDetector(sample_rate=SAMPLE_RATE)


def _offer(q: queue.Queue, item) -> None:
    try:
        q.put_nowait(item)
    except queue.Full:
        pass


def server_is_running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.35):
            return True
    except OSError:
        return False


def start_server_if_needed() -> bool:
    """Start the local web server only when its port is not already listening."""
    global starting_server
    if server_is_running():
        return True
    with state_lock:
        if starting_server:
            return False
        starting_server = True
    try:
        cache_dir = Path.home() / ".cache" / "nightabyss"
        cache_dir.mkdir(parents=True, exist_ok=True)
        log_path = cache_dir / "clap-web.log"
        with log_path.open("ab", buffering=0) as log_handle:
            subprocess.Popen(
                [str(BASE_DIR / "nightabyss.sh"), "web", "--port", str(PORT)],
                cwd=BASE_DIR, stdin=subprocess.DEVNULL, stdout=log_handle,
                stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
            )
        deadline = time.monotonic() + SERVER_WAIT_SECONDS
        while time.monotonic() < deadline:
            if server_is_running():
                print("NightAbyssAgent server is ready.", flush=True)
                return True
            time.sleep(0.25)
        print(f"NightAbyssAgent server did not start. Check {log_path}", flush=True)
        return False
    except OSError as exc:
        print(f"Could not start NightAbyssAgent: {exc}", flush=True)
        return False
    finally:
        with state_lock:
            starting_server = False


def server_wake_status() -> tuple[str, dict] | None:
    """Return token and current voice-page status from the local authenticated API."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/voice", timeout=1.5) as response:
            html = response.read().decode("utf-8", errors="replace")
        match = re.search(r'const TOKEN="([^"]+)"', html)
        if not match or match.group(1) == "__TOKEN__":
            return None
        token = match.group(1)
        request = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/api/wake-state?probe=1",
            headers={"X-NightAbyss-Token": token},
        )
        with urllib.request.urlopen(request, timeout=1.5) as response:
            return token, json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return None


def signal_existing_page(token: str) -> bool:
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/api/wake-signal",
        data=b"{}", method="POST",
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{PORT}", "X-NightAbyss-Token": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=1.5) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def focus_chrome_window() -> None:
    wmctrl = shutil.which("wmctrl")
    if wmctrl:
        subprocess.run([wmctrl, "-a", "NightAbyssAgent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return
    xdotool = shutil.which("xdotool")
    if xdotool:
        subprocess.run([xdotool, "search", "--onlyvisible", "--name", "NightAbyssAgent", "windowactivate", "--sync"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def find_chrome() -> str | None:
    configured = os.getenv("NIGHTABYSS_CHROME_BIN", "").strip()
    if configured:
        if Path(configured).is_file() and os.access(configured, os.X_OK):
            return configured
        found = shutil.which(configured)
        if found:
            return found
        print(f"NIGHTABYSS_CHROME_BIN not found: {configured}", flush=True)
        return None
    for name in ("google-chrome-stable", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def open_voice_mode() -> None:
    """Focus/wake one existing page, otherwise open a new Chrome voice page."""
    global last_wake_at
    now = time.monotonic()
    if now - last_wake_at < WAKE_COOLDOWN:
        _offer(status_events, "Wake ignored by cooldown.")
        return
    last_wake_at = now
    print("\nConfirmed double finger-snap. Waking NightAbyssAgent…", flush=True)
    if not start_server_if_needed():
        return

    status = server_wake_status()
    if status:
        token, state = status
        if state.get("page_alive") and state.get("active"):
            print("NightAbyssAgent is already active; ignoring the snap.", flush=True)
            return
        if state.get("page_alive") and signal_existing_page(token):
            focus_chrome_window()
            print("Woke the existing NightAbyssAgent Voice page.", flush=True)
            return

    chrome = find_chrome()
    if not chrome:
        print("Google Chrome not found. Install Chrome or set NIGHTABYSS_CHROME_BIN; Firefox will not be used.", flush=True)
        return
    try:
        subprocess.Popen([chrome, URL], cwd=BASE_DIR, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
        print("Opened Chrome Voice mode. Allow microphone access if asked.", flush=True)
    except OSError as exc:
        print(f"Could not open Chrome: {exc}", flush=True)


def audio_callback(indata, frames, time_info, status) -> None:
    """Classify each 5 ms frame; only matched sharp broadband snap pairs can wake."""
    if status:
        _offer(status_events, f"Audio status: {status}")
    mono = np.asarray(indata[:, 0], dtype=np.float32)
    now = time.monotonic()
    for start in range(0, len(mono), FRAME_SAMPLES):
        frame = mono[start:start + FRAME_SAMPLES]
        if len(frame) < 64:
            continue
        event = detector.process_frame(frame, now + start / SAMPLE_RATE)
        f = detector.last_features
        if event == "first" and detector.verbose and f:
            _offer(status_events, f"Snap-like transient: peak={f.peak:.2f} rms={f.rms:.3f} crest={f.crest:.1f} HF={f.high_ratio:.2f}; waiting for matched second snap.")
        elif event == "double":
            _offer(status_events, "DOUBLE FINGER-SNAP CONFIRMED")
            try:
                wake_events.put_nowait(None)
            except queue.Full:
                pass


def main() -> int:
    if FRAME_SAMPLES < 64:
        print("NIGHTABYSS_SNAP_FRAME_SAMPLES must be at least 64.", flush=True)
        return 2
    print("=" * 48)
    print("          NightAbyssAgent FINGER-SNAP WAKE")
    print("=" * 48)
    print(f"Microphone device : {DEVICE if DEVICE is not None else 'system default'}")
    print(f"Sample rate       : {SAMPLE_RATE} Hz")
    print(f"Snap pair window  : {detector.min_gap:.2f}–{detector.max_gap:.2f} seconds")
    print(f"Peak/RMS/crest/HF : {detector.min_peak:.2f} / {detector.min_rms:.3f} / {detector.min_crest:.1f} / {detector.min_high_ratio:.2f}")
    print(f"Wake URL          : {URL}")
    print("Waiting for two matching finger snaps. Background noise and ordinary sustained sounds are rejected.")
    print("Press Ctrl+C to stop.\n", flush=True)

    try:
        with sd.InputStream(device=DEVICE, channels=1, samplerate=SAMPLE_RATE,
                            blocksize=FRAME_SAMPLES, dtype="float32", callback=audio_callback):
            print("Listener active.", flush=True)
            while True:
                while True:
                    try:
                        print(status_events.get_nowait(), flush=True)
                    except queue.Empty:
                        break
                try:
                    wake_events.get(timeout=0.1)
                except queue.Empty:
                    # Clear stale first-snap candidates; a single snap never wakes NightAbyssAgent.
                    if detector.first_snap and time.monotonic() - detector.first_snap[0] > detector.max_gap:
                        detector.reset_pair()
                    continue
                threading.Thread(target=open_voice_mode, daemon=True).start()
    except KeyboardInterrupt:
        print("\nFinger-snap listener stopped.", flush=True)
    except Exception as exc:
        print(f"Listener failed on microphone device {DEVICE if DEVICE is not None else 'system default'}: {exc}", flush=True)
        print("Check with: python -c 'import sounddevice as sd; print(sd.query_devices())'", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
