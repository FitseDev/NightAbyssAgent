#!/usr/bin/env python3
"""Background sustained-whistle listener that wakes NightAbyssAgent Voice mode in Chrome."""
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
from whistle_detector import WhistleDetector

BASE_DIR = Path(__file__).resolve().parent
paths.load_env()
PORT = int(os.getenv("NIGHTABYSS_PORT", "8765"))
URL = f"http://127.0.0.1:{PORT}/voice?wake=1"
_whistle_device = (os.getenv("NIGHTABYSS_WHISTLE_DEVICE") or os.getenv("NIGHTABYSS_CLAP_DEVICE") or "").strip()
DEVICE = int(_whistle_device) if _whistle_device else None  # None = system default input
SAMPLE_RATE = int(os.getenv("NIGHTABYSS_WHISTLE_SAMPLE_RATE", "48000"))
HOP_SAMPLES = int(os.getenv("NIGHTABYSS_WHISTLE_HOP_SAMPLES", "1024"))
WAKE_COOLDOWN = float(os.getenv("NIGHTABYSS_WHISTLE_WAKE_COOLDOWN", "4.0"))
SERVER_WAIT_SECONDS = 15.0

wake_events: queue.Queue[None] = queue.Queue(maxsize=1)
status_events: queue.Queue[str] = queue.Queue(maxsize=12)
state_lock = threading.Lock()
last_wake_at = float("-inf")
starting_server = False
detector = WhistleDetector(sample_rate=SAMPLE_RATE, hop_samples=HOP_SAMPLES)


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
        log_path = cache_dir / "whistle-web.log"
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
        f"http://127.0.0.1:{PORT}/api/wake-signal", data=b"{}", method="POST",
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
    global last_wake_at
    now = time.monotonic()
    if now - last_wake_at < WAKE_COOLDOWN:
        _offer(status_events, "Wake ignored by cooldown.")
        return
    last_wake_at = now
    print("\nConfirmed sustained whistle. Waking NightAbyssAgent…", flush=True)
    if not start_server_if_needed():
        return

    status = server_wake_status()
    if status:
        token, state = status
        if state.get("page_alive") and state.get("active"):
            print("NightAbyssAgent is already active; ignoring the whistle.", flush=True)
            return
        if state.get("page_alive") and signal_existing_page(token):
            focus_chrome_window()
            print("Woke the existing NightAbyssAgent Voice page.", flush=True)
            return

    chrome = find_chrome()
    if not chrome:
        print("Google Chrome not found. Set NIGHTABYSS_CHROME_BIN; Firefox will not be used.", flush=True)
        return
    try:
        subprocess.Popen([chrome, URL], cwd=BASE_DIR, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
        print("Opened Chrome Voice mode. Allow microphone access if asked.", flush=True)
    except OSError as exc:
        print(f"Could not open Chrome: {exc}", flush=True)


def audio_callback(indata, frames, time_info, status) -> None:
    if status:
        _offer(status_events, f"Audio status: {status}")
    mono = np.asarray(indata[:, 0], dtype=np.float32)
    now = time.monotonic()
    for start in range(0, len(mono) - HOP_SAMPLES + 1, HOP_SAMPLES):
        chunk = mono[start:start + HOP_SAMPLES]
        event = detector.process_chunk(chunk, now + start / SAMPLE_RATE)
        f = detector.last_features
        if event == "candidate" and os.getenv("NIGHTABYSS_WHISTLE_VERBOSE", "0") == "1" and f:
            _offer(status_events, f"Whistle-like tone: {f.frequency:.0f} Hz, RMS={f.rms:.3f}, tonal={f.tonal_ratio:.2f}; checking sustain.")
        elif event == "wake":
            _offer(status_events, "SUSTAINED WHISTLE CONFIRMED")
            try:
                wake_events.put_nowait(None)
            except queue.Full:
                pass


def main() -> int:
    if HOP_SAMPLES < 256:
        print("NIGHTABYSS_WHISTLE_HOP_SAMPLES must be at least 256.", flush=True)
        return 2
    print("=" * 48)
    print("             NightAbyssAgent WHISTLE WAKE")
    print("=" * 48)
    print(f"Microphone device : {DEVICE if DEVICE is not None else 'system default'}")
    print(f"Sample rate       : {SAMPLE_RATE} Hz")
    print(f"Whistle band      : {detector.min_frequency:.0f}–{detector.max_frequency:.0f} Hz")
    print(f"Minimum sustain   : {detector.frames_required * HOP_SAMPLES / SAMPLE_RATE:.2f} seconds")
    print(f"Minimum RMS       : {detector.min_rms:.3f}")
    print(f"Wake URL          : {URL}")
    print("Whistle a clear, steady tone for about half a second. Speech and short sounds should be ignored.")
    print("No audio is recorded or saved. Press Ctrl+C to stop.\n", flush=True)

    try:
        with sd.InputStream(device=DEVICE, channels=1, samplerate=SAMPLE_RATE,
                            blocksize=HOP_SAMPLES, dtype="float32", callback=audio_callback):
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
                    continue
                threading.Thread(target=open_voice_mode, daemon=True).start()
    except KeyboardInterrupt:
        print("\nWhistle listener stopped.", flush=True)
    except Exception as exc:
        print(f"Listener failed on microphone device {DEVICE if DEVICE is not None else 'system default'}: {exc}", flush=True)
        print("Check with: python -c 'import sounddevice as sd; print(sd.query_devices())'", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
