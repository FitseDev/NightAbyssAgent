# Troubleshooting

Start here when NightAbyssAgent will not start, cannot answer, has no sound, or refuses an action.

Run commands from the project folder with the virtual environment active:

```bash
cd ~/NightAbyssAgent
source .venv/bin/activate
./nightabyss.sh doctor        # checks that the app imports
./nightabyss.sh test          # full offline test suite (uses a throwaway home)
```

Useful logs and history:

- `journalctl --user -u nightabyss -f` — web server installed with `install-commands.sh` or `install-autostart.sh`
- `~/.config/nightabyss/` — Google OAuth credentials/tokens (Gmail and Calendar)
- `~/.local/share/nightabyss/` — SQLite database, settings, personalization docs, notes, backups

## Installation and Python

### `ImportError: cannot import name 'genai'` or `No module named ...`

The virtual environment is not active or dependencies are not installed.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

Check with `which python`; it should point inside `.venv`. The `(.venv)` prompt prefix confirms it.

### `error: externally-managed-environment` from pip

Arch (and newer Debian/Ubuntu) block pip installs into system Python (PEP 668). Always install inside `.venv` as above. Do not use `--break-system-packages`.

### Missing `.env`, placeholder key, or "readable by others"

```bash
cp .env.example .env
nano .env                 # set GEMINI_API_KEY from https://aistudio.google.com/apikey
chmod 600 .env
```

NightAbyssAgent exits when `.env` is missing and `GEMINI_API_KEY` is absent. The mode warning means other local users can read your key; `chmod 600` fixes it. Never commit `.env`; `.gitignore` excludes it.

### Dotfiles lost their leading dot after download

Some browsers save `.env.example` or `.gitignore` as `env.example` or `gitignore`. Rename them back (`mv env.example .env.example`, `mv gitignore .gitignore`). If you end up with a stray `gitignore`, delete it; only `.gitignore` matters.

### Upgrading from JARVIS Cloud Starter

NightAbyssAgent was formerly JARVIS Cloud Starter. Stop the old server and wake listeners before moving the folder to `~/NightAbyssAgent`; a running server keeps serving the old directory and database.

On the first start, NightAbyssAgent copies legacy data without deleting it:

- `~/.local/share/jarvis/` → `~/.local/share/nightabyss/` (including `jarvis.sqlite3`, renamed to `nightabyss.sqlite3` inside the new folder)
- `~/.config/jarvis/` → `~/.config/nightabyss/` (Gmail/Calendar credentials and tokens; any stale `calendar/pending-write.json` is not copied)
- Old `JARVIS_*` variables in `.env` or the shell are used as fallbacks when `NIGHTABYSS_*` is missing. Rename them when convenient.
- `JARVIS_PERSONA.md` is copied to `NIGHTABYSS_PERSONA.md` if the new document does not exist. The legacy file stays on disk.

Old `jarvis.service`, `jarvis-clap.service` and `jarvis-whistle.service` units, the `jarvis` command, and old desktop launchers still point at the old project folder. Re-run the install scripts from `~/NightAbyssAgent`, then disable/remove the old units and launchers. Verify with `./nightabyss.sh doctor` after copying your `.env` and activating `.venv`.

## Server and browser access

### `FileNotFoundError: ... web/index.html`

`web.py` expects the HTML files in `web/`. Clone or extract the whole repository instead of copying only Python files, and keep `web/`, `templates/`, `docs/` and `systemd/` together.

### `OSError: [Errno 98] Address already in use`

Another NightAbyssAgent server is already listening on the port.

```bash
ss -ltnp | grep 8765
# stop your old server, or use another port:
python main.py web --port 8780
```

If you use `install-commands.sh`, the systemd service owns the server; use `nightabyss web off` or `systemctl --user stop nightabyss`. The default port is `8765`. Custom ports must match everywhere:

- `--port N` on `python main.py web`
- `NIGHTABYSS_PORT=N` in `.env` (read by `main.py`, `nightabyss` commands and wake listeners)
- `ExecStart=... --port N` in `~/.config/systemd/user/nightabyss.service` (systemd does not read `.env` itself)
- `http://127.0.0.1:N` in the browser

### `403 forbidden` or buttons do nothing

Open exactly `http://127.0.0.1:<port>` or `http://localhost:<port>` (not a LAN IP or another hostname), then hard-reload with `Ctrl+Shift+R`.

NightAbyssAgent binds to `127.0.0.1` only, checks the `Host` header, and requires a matching `Origin` plus a random token generated on each server start. After restarting the server, every old tab has a stale token, so reload it. Do not bind the server to `0.0.0.0`; it is not designed to be exposed to a network.

### "NightAbyssAgent is busy" (HTTP 409)

Only one request runs at a time because there is one shared conversation. Wait for the current answer, close any open approval dialog, then retry. An unanswered confirmation dialog is treated as denied after 120 seconds.

## Model and quota

### 404 / "Model not found for your account"

`NIGHTABYSS_MODEL` names a model that is not available to your key. Check the official Gemini model list, choose one marked Free Tier, update `.env`, and restart:

```dotenv
NIGHTABYSS_MODEL=gemini-3.1-flash-lite
```

### 429 / "Quota/rate limit reached"

The free tier has per-minute and per-day limits. Wait for the reset, shorten long conversations with `/clear` or **Clear context**, and avoid unnecessary tool round-trips. The usage counter in the header is a local estimate; set `NIGHTABYSS_DAILY_LIMIT` to match your AI Studio limit and get a warning at 80%.

There is no paid fallback by design. Do not enable billing as a workaround.

### 400 / 401 / 403 "Request rejected"

Check that `GEMINI_API_KEY` is a valid AI Studio key with no quotes or extra spaces, and that `NIGHTABYSS_MODEL` is spelled correctly. Run `/doctor` in the CLI.

## Voice output (NightAbyssAgent listens but does not speak)

First check the basics:

```bash
which espeak-ng && espeak-ng "voice test"
python main.py web --port 8765
```

Install the local engine on Arch with `sudo pacman -S espeak-ng`, and confirm your system output device and volume.

### Voice page (`/`)

- The **VOICE** button cycles `BROWSER` → `LOCAL (ROBOT)` → `OFF`. If it says `OFF`, no reply is spoken. Click it until you reach `BROWSER` or `LOCAL`.
- In default automatic mode NightAbyssAgent uses the browser's own voices when present. Browser speech can fail with `not-allowed` before your first click, when speech synthesis is unavailable, or when a network voice cannot start. On error or after a 3-second start timeout NightAbyssAgent automatically switches to local `espeak-ng` and remembers `LOCAL`.
- Browser voices may never become audible on Linux without a working speech backend. Choose `LOCAL (ROBOT)` for a guaranteed offline voice.
- Click **VOICE CHECK**. It tests the server, local engine, microphone level and a test phrase, and reports the exact failure. If browser speech fails it says so and indicates a switch to the local voice.
- If the page was woken by clap/whistle without any click, Chrome may block audio until you interact with the page. Tap the core or **MIC** once, then try again.
- **HANDS-FREE** keeps the microphone open between turns. **Esc** or tapping while NightAbyssAgent speaks interrupts it.

### Text page (`/text`)

- Tick **Voice** in the controls to speak replies. The text page always uses the local server voice (`espeak-ng`, or Piper if configured); it does not use browser speech.
- If the audio is blocked, tap **Mic** once and resend; the page shows a banner explaining the error.
- Local voice errors are shown as messages ("Audio playback failed", "Tap Mic once", "Install espeak-ng").

### `503` from `/api/tts` / "No local voice engine"

No usable local TTS command was found. Install `espeak-ng`, check `which espeak-ng`, and restart the server. If you configured `NIGHTABYSS_PIPER_MODEL`, confirm `piper` is installed and the model path is correct.

### Browser speech vs. local speech

- **BROWSER**: natural voices from Chrome/Edge. Google's online voices send reply text to Google; they need a network connection. Some Linux setups expose voices that never produce audio.
- **LOCAL (ROBOT)**: `espeak-ng` on your machine (or Piper if configured). Offline, always available, robotic.
- On the voice page, mouth movement is simulated in browser mode and follows the audio level in local mode.

## Microphone and speech input

### Microphone blocked or no permission prompt

Open `http://127.0.0.1:<port>` (not another address), click the lock/site-information icon in the address bar, allow the microphone, and reload with `Ctrl+Shift+R`. Embedded preview panes can block microphone access.

### "Speech service unreachable" / recognition error `network`

Chrome and Edge perform speech recognition through Google's online service. Plain Chromium builds often lack the required keys, and offline use fails. Use Google Chrome or Microsoft Edge, or use Firefox (see below).

### Firefox

Firefox has no built-in `SpeechRecognition`, so both pages fall back to recording a short clip on your pause and sending it to Gemini via `/api/stt`. That counts as one Gemini request per utterance and sends audio to Google under the free-tier terms. For wake-word/clap flows and built-in recognition, use Chrome or Edge.

Firefox also often exposes no speech synthesis voices; select `LOCAL (ROBOT)` on the voice page or tick **Voice** on the text page so `espeak-ng` speaks.

### "I heard nothing" / quiet meter

Choose the correct input device in your system sound settings. Speak a full sentence and then pause; capture stops after about 1.3 seconds of quiet. Keep the tab in the foreground while listening.

## Files, writes and approvals

### "Refused: writes are disabled"

Writes are off every time NightAbyssAgent starts. Enable them in the header/tools (**Writes**/**Allow writes**) or with `/writes on` in the CLI. Every write still asks for confirmation; turning writes on never grants automatic writes.

### A tool or folder is blocked

NightAbyssAgent only works inside allowed roots (`NIGHTABYSS_ROOTS`, default `~/NightAbyssFiles`). Add a folder with `/roots add ~/Documents` in the CLI, or set `NIGHTABYSS_ROOTS=/a:/b` in `.env`. The browser and the model cannot change roots.

Always blocked, even inside allowed folders: hidden files/folders, names containing `password`, `secret`, `token`, `.key`, `.pem`, `id_rsa`, `.kdbx`, and system folders. Deletions move items to `<root>/.nightabyss-trash/<timestamp>/`; **Undo file change** reverses the last applied plan.

### PDF reading fails or returns nothing

Install poppler (`sudo pacman -S poppler`). PDF tools read up to the first 30 pages. Previewing a file with `show_file` does not send its contents to the model; reading it with `read_file` does.

### Calendar save button is missing or the plan never applies

Enable **Writes** first. File plans and Calendar create/update actions still require your click. Calendar actions open a `YES — SAVE` / `NO — CANCEL` dialog; do not reply with text expecting it to save.

## Personalization, memory and privacy

- Documents live in `~/.local/share/nightabyss/personal/` (owner-only). The old imported master context filename is automatically copied to `MASTER_CONTEXT.md` without deleting the old file.
- Memories, audit metadata and usage live in `~/.local/share/nightabyss/nightabyss.sqlite3`.
- Exports and backups are **not encrypted**. Store them privately.
- Nothing personal is loaded from the repository; templates under `templates/` are neutral and used only on first run.
- To inspect what a request sent, use **Personalization → CONTEXT USED**, or `/context` and `/audit` in the CLI. Full behavior is documented in [docs/PERSONALIZATION.md](docs/PERSONALIZATION.md).

### Reset or repair personalization

Missing or invalid documents are never silently replaced with empty files; NightAbyssAgent uses a flagged fallback or the last known good version. You can inspect documents and revisions on `/personal` or via `/profile`. Restore an earlier revision there, or edit files directly in `~/.local/share/nightabyss/personal/`.

## Gmail integration

Gmail is optional and **read-only**.

1. In Google Cloud Console, create or select a project, enable the **Gmail API**, and configure an OAuth consent screen.
2. Create an OAuth client ID of type **Desktop app** and download the JSON.
3. Save it as `~/.config/nightabyss/gmail/credentials.json` and run `chmod 600` on it (or set `NIGHTABYSS_GMAIL_CREDENTIALS`).
4. Install the optional dependencies:

   ```bash
   .venv/bin/pip install -r requirements-gmail.txt
   ```

5. Start NightAbyssAgent and ask "any unread email?". A browser opens for Google consent; the token is stored at `~/.config/nightabyss/gmail/token.json` (mode 600).

Errors:

- **"OAuth is not configured"** — the credentials JSON is missing or the path is wrong.
- **"Google OAuth dependencies are missing"** — install `requirements-gmail.txt` inside `.venv`.
- **"Google OAuth did not complete"** — the consent screen is not configured for your account (add yourself as a test user), or the client is not a Desktop app client.
- Gmail content is treated as untrusted data; NightAbyssAgent can read/search/list only. It cannot send, archive, label or delete mail.

## Google Calendar integration

1. Enable the **Google Calendar API** in the same Google Cloud project.
2. Reuse the Desktop OAuth client JSON at `~/.config/nightabyss/gmail/credentials.json`, or set `NIGHTABYSS_CALENDAR_CREDENTIALS` to another Desktop client JSON.
3. Install the optional dependencies:

   ```bash
   .venv/bin/pip install -r requirements-calendar.txt
   ```

4. Start NightAbyssAgent and ask "what's on my calendar?". Approve the requested Calendar scope; the token is saved at `~/.config/nightabyss/calendar/token.json` (mode 600).

Calendar uses the narrow `calendar.events.owned` scope. An older read-only token does not have the writable scope, so NightAbyssAgent asks you to authorize again; the old token is left untouched until the new consent succeeds. Creating or updating events requires **Writes on** and the in-page `YES — SAVE` confirmation. Times must include a timezone offset, for example `2026-10-24T09:00:00+03:00`.

## Wake triggers (clap / whistle)

See [docs/WAKE_TRIGGERS.md](docs/WAKE_TRIGGERS.md) for full setup. Common failures:

- **No reaction to clap/whistle** — wrong input device. List devices with `.venv/bin/python -c "import sounddevice as sd; print(sd.query_devices())"`, then set `NIGHTABYSS_CLAP_DEVICE` or `NIGHTABYSS_WHISTLE_DEVICE` in `.env` (system default is used when unset).
- **Listener starts a second server or Chrome opens the wrong port** — server and listener ports differ. Set `NIGHTABYSS_PORT` consistently and restart both.
- **Chrome not found** — install Google Chrome or set `NIGHTABYSS_CHROME_BIN`; Firefox and plain Chromium are intentionally not auto-launched.
- **Chrome opens but NightAbyssAgent does not listen** — allow microphone access for the dedicated Chrome profile and click MIC once.
- **Service fails at login** — check `WorkingDirectory`/`ExecStart` paths in the unit and view `journalctl --user -u nightabyss-clap -f`.
- Detection is too sensitive or not sensitive enough: tune `NIGHTABYSS_SNAP_*` / `NIGHTABYSS_WHISTLE_*` values from the unit files. The detectors never store audio.

## Autostart, launcher and systemd

### `nightabyss: command not found`

`install-commands.sh` adds `~/.local/bin` to the PATH line in your shell rc file. Open a new terminal, or run:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Check that `~/.local/bin/nightabyss` exists.

### `nightabyss web on` fails

```bash
systemctl --user status nightabyss.service --no-pager
journalctl --user -u nightabyss.service -n 50 --no-pager
```

Common causes: server is not installed (`bash install-commands.sh`), `.venv` or `.env` is missing, or the port is already used by a manually started server. `nightabyss web off` stops the service and closes the dedicated Chrome window.

### Hyprland or another tiling window manager

XDG autostart entries may not run. Add the full path to your config instead:

```lua
-- Hyprland 0.55+ Lua config, inside hl.on("hyprland.start", function() ... end)
hl.exec_cmd("/home/YOU/.local/bin/nightabyss web on")
```

Older configs: `exec-once = /home/YOU/.local/bin/nightabyss web on`. Validate with `hyprctl configerrors`.

### The launcher's Chrome window has no microphone permission

NightAbyssAgent opens Chrome with its own profile (`~/.local/share/nightabyss-chrome-profile`), so permissions are separate from your normal browser. Allow the microphone in that window once. Chrome is found as `google-chrome-stable` or `google-chrome`; override with `NIGHTABYSS_CHROME` (launcher) or `NIGHTABYSS_CHROME_BIN` (wake listeners). Add extra Chrome flags with `NIGHTABYSS_CHROME_FLAGS`.

## Quick reference

### Start commands

```bash
source .venv/bin/activate
python main.py                     # terminal mode
python main.py web                 # browser mode: voice at /, text at /text, personalization at /personal
python main.py web --port 8780 --open
./nightabyss.sh web --open             # uses .venv and the default port
./nightabyss.sh test                   # full test suite
```

### Key `.env` settings

| Variable | Purpose | Default |
|---|---|---|
| `GEMINI_API_KEY` | Google AI Studio key (required) | — |
| `NIGHTABYSS_MODEL` | Free-Tier Gemini model | `gemini-3.1-flash-lite` |
| `NIGHTABYSS_PERSONA` | `nightabyss` or `plain` | `nightabyss` |
| `NIGHTABYSS_MEMORY` | `on` / `off` | `on` |
| `NIGHTABYSS_ROOTS` | Allowed folders, `:`-separated | `~/NightAbyssFiles` |
| `NIGHTABYSS_VAULT` | Optional Obsidian vault allowed folder | unset |
| `NIGHTABYSS_DAILY_LIMIT` | Usage warning threshold | unset |
| `NIGHTABYSS_PORT` | Web port for CLI/server/listeners | `8765` |
| `NIGHTABYSS_PIPER_MODEL` | Optional Piper voice model | unset |
| `NIGHTABYSS_GMAIL_*`, `NIGHTABYSS_CALENDAR_*` | Optional OAuth file overrides | `~/.config/nightabyss/...` |

### Public endpoints and pages

- `http://127.0.0.1:<port>/` — voice page
- `/text` — text and mic chat
- `/personal` — personalization, memory, import/export
- `/api/state`, `/api/history`, `/api/tts`, `/api/stt` — local API (Host/Origin/token protected)

### Ports and hosts

Never expose NightAbyssAgent to `0.0.0.0` or the public internet. It has no remote authentication beyond the local token and is designed for loopback use only. For remote access, use an authenticated tunnel/VPN on top of localhost; do not edit the bind address in `web.py`.
