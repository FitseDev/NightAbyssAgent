# Wake triggers: double-clap and whistle

NightAbyssAgent can listen in the background for a double finger-snap or a sustained whistle. These listeners are optional and additive: they do not change file permissions, write confirmations or the safety model.

## What they do

- **Double finger-snap** (`clap_listener.py`): two sharp broad-band snaps in a short window wake NightAbyssAgent.
- **Sustained whistle** (`whistle_listener.py`): a steady tone in the whistle range for about half a second wakes NightAbyssAgent.
- If the voice page is already open and sleeping, the listener wakes that page through the local server.
- If no browser page is open, the listener starts the web server when needed and opens Google Chrome at `http://127.0.0.1:<port>/voice?wake=1`.
- The voice page starts hands-free conversation. Say `close`, `close NightAbyss`, `sleep`, `go to sleep`, `goodbye` or `shut down` to return to sleep.
- The listeners do not record or store audio. Only short feature windows are analysed in memory, and the microphone is not opened by the browser while it is asleep.

The wake page uses Google Chrome or Microsoft Edge for speech recognition. Firefox is never launched automatically, and plain Chromium usually lacks Google's speech-recognition keys.

## Requirements

```bash
python -m pip install -r requirements.txt   # includes numpy and sounddevice
sudo pacman -S google-chrome espeak-ng      # Arch Linux
```

Use the project's virtual environment (`.venv`) for both manual runs and systemd units.

## Find your microphone device

By default both listeners use the system's default input device. To choose a specific device:

```bash
.venv/bin/python -c "import sounddevice as sd; print(sd.query_devices())"
```

Copy the desired input device number into `.env`:

```dotenv
NIGHTABYSS_CLAP_DEVICE=7        # input device index, or leave unset for the system default
NIGHTABYSS_WHISTLE_DEVICE=7     # optional fallback chain: whistle -> clap -> system default
NIGHTABYSS_PORT=8765            # must match the web server port
```

Both listeners load `.env` from the project folder. `NIGHTABYSS_PORT` also controls the port the web server uses when started via `python main.py web` or `nightabyss.sh`.

## Manual test

If an older NightAbyssAgent server is running on the same port, stop it first so the updated `web.py` is loaded.

```bash
./nightabyss.sh web --port 8765 &
.venv/bin/python clap_listener.py
# or
.venv/bin/python whistle_listener.py
```

Snap twice (or whistle steadily) and Chrome should open the voice page, greet you and start listening. Allow microphone access the first time Chrome asks.

If Chrome opens but listening does not start on the very first run, allow the microphone for that profile and click MIC once, then test again. In a tiling window manager, Chrome may open behind other windows.

## Start automatically at login (systemd user units)

The bundled units assume the project is cloned at `~/NightAbyssAgent`. If your path differs, edit `WorkingDirectory` and `ExecStart` in the copied unit.

```bash
mkdir -p ~/.config/systemd/user
cp systemd/nightabyss-clap.service ~/.config/systemd/user/
cp systemd/nightabyss-whistle.service ~/.config/systemd/user/   # optional
systemctl --user daemon-reload
systemctl --user enable --now nightabyss-clap.service
systemctl --user enable --now nightabyss-whistle.service
```

Check status and logs:

```bash
systemctl --user status nightabyss-clap.service
journalctl --user -u nightabyss-clap.service -f
```

Stop and disable:

```bash
systemctl --user disable --now nightabyss-clap.service
systemctl --user disable --now nightabyss-whistle.service
```

Tuning variables such as `NIGHTABYSS_SNAP_MIN_PEAK`, `NIGHTABYSS_WHISTLE_MIN_HZ` and cooldowns are listed in the unit files and in `snap_detector.py` / `whistle_detector.py`. For most rooms the defaults work; lower `NIGHTABYSS_SNAP_MIN_RMS` or `NIGHTABYSS_WHISTLE_MIN_RMS` only if detection is unreliable, and raise them if ordinary sounds trigger it.

## Chrome path

If Chrome is not on `PATH` or has a different binary name:

```dotenv
NIGHTABYSS_CHROME_BIN=/usr/bin/google-chrome-stable
```

The listeners also ship with unit tests:

```bash
.venv/bin/python -m unittest tests.test_snap_detector tests.test_whistle_detector tests.test_whistle_integration -v
```

## Related

- [README](../README.md)
- [Troubleshooting](../TROUBLESHOOTING.md)
