# NightAbyssAgent

A local-first voice and text assistant for Linux, built on Google Gemini's Free Tier. NightAbyssAgent runs in your terminal and in your browser, keeps your data on your machine, asks before changing files, and is designed to stay within zero-cost limits.

It is not just a chat wrapper: it remembers approved facts, selects only relevant personal context for each request, searches and previews files inside folders you allow, reads Gmail (optional, read-only), manages Google Calendar events with explicit confirmation (optional), and can optionally wake on a double-clap or a whistle.

> **Free Tier only.** NightAbyssAgent has no paid fallback. If the free quota runs out, it reports the error and waits. Never enable billing as a workaround.

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Install](#install)
- [Configure](#configure)
- [Run NightAbyssAgent](#run-nightabyss)
- [Browser pages](#browser-pages)
- [Voice and speech](#voice-and-speech)
- [Files, writes and safety](#files-writes-and-safety)
- [Personalization and memory](#personalization-and-memory)
- [Optional Google integrations](#optional-google-integrations)
- [Wake triggers: clap and whistle](#wake-triggers-clap-and-whistle)
- [Autostart and launcher](#autostart-and-launcher)
- [Tests](#tests)
- [Privacy and security](#privacy-and-security)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)

---

## Features

- **Terminal mode** (`cli.py`): rich prompt, local file commands, per-request usage meter, inbox-free diagnostics and a permission gate for every tool.
- **Browser mode** (`web.py`): voice page at `/`, text chat at `/text`, personalization and memory at `/personal`. One shared conversation and one local server bound to `127.0.0.1`.
- **Voice conversation**:
  - Chrome/Edge built-in speech recognition, or Firefox/other browsers recording a short clip that Gemini transcribes.
  - Browser speech synthesis (Chrome/Edge) with automatic fallback to local `espeak-ng` (or optional Piper), plus per-word highlighting and voice waveforms.
  - Hands-free mode, sleep phrases, voice check diagnostics and clear error banners.
- **Text chat** with optional local voice replies and push-to-talk microphone input.
- **Personalization**: private Markdown documents (persona, truth rules, profile, project context, master context) and structured memories with provenance, confirmation levels and cloud-eligibility flags. Only relevant, permitted context is sent to Gemini.
- **Safe file tools**: list, find, search, read, preview, create, and plan-based reorganize/trash inside folders you approve. Writes are off by default and every change requires your confirmation. Undo reverses the last applied plan.
- **Everyday tools**: to-dos with due dates, daily brief, activity log, backups, export to Obsidian, usage estimate.
- **Optional Google integrations**: read-only Gmail search/list/open, and Google Calendar read plus create/update behind a `YES — SAVE` popup.
- **Optional wake triggers**: background double-finger-snap and sustained-whistle listeners that open or wake the voice page in Google Chrome.
- **Offline test suite**: 100+ unit tests covering file safety, permission gates, web security, personalization, memory, retrieval evaluation, Gmail/Calendar foundations and wake detectors.

## How it works

NightAbyssAgent is a small set of Python modules plus static browser pages. No cloud backend or build step is required.

1. `main.py` loads `.env`, validates `GEMINI_API_KEY`, opens the local SQLite database and creates a `Brain` backed by the `google-genai` SDK.
2. The CLI (`cli.py`) or local web server (`web.py`) sends turns to `Brain.ask()`.
3. `context.py` assembles each request from application rules, the persona/truth documents, the always-apply profile section, relevant project sections, selected memories, and recent conversation turns. What was sent is recorded in the inspector (`/context`, `/audit`).
4. `nightabyss_core.py` exposes tools with a declared effect (`read`, `write`, `memory`, `notes`). Every tool call passes through the permission gate; write actions require **Writes on** plus confirmation, and every outcome is recorded for the action report.
5. `files.py` enforces allowed roots, blocks hidden/secret-looking paths, stores deletes in `.nightabyss-trash`, and journals applied plans for undo.
6. `memory.py` stores structured facts, audit metadata and request history in `~/.local/share/nightabyss/nightabyss.sqlite3`. `personal.py` owns the Markdown documents under `~/.local/share/nightabyss/personal/`. Neither lives in the repository.
7. `speech.py` synthesizes local WAV audio with `espeak-ng` (or Piper). Browser speech synthesis is handled in `web/voice.html`.
8. `web.py` serves `web/*.html` on `127.0.0.1`, substitutes a per-run token, checks `Host` and `Origin` on POST, and sends a strict Content Security Policy.
9. Optional listeners (`clap_listener.py`, `whistle_listener.py`) use `sounddevice` and the detectors in `snap_detector.py` / `whistle_detector.py`. They only detect; no audio is stored.
10. `integrations/gmail/` and `integrations/google_calendar/` add optional Google OAuth tools; they are loaded only when called and fail with actionable messages if credentials are not configured.

## Requirements

- Linux (developed on Arch; Debian/Ubuntu package names are noted below)
- Python 3.10 or newer
- A Google AI Studio API key (Free Tier)
- Arch packages:
  ```bash
  sudo pacman -S --needed python python-pip espeak-ng
  # optional, for PDF reading: poppler
  # optional, for browser speech recognition: google-chrome or microsoft-edge (AUR)
  ```
  Debian/Ubuntu equivalent:
  ```bash
  sudo apt install python3 python3-venv python3-pip espeak-ng
  # optional: poppler-utils
  ```
- Google Chrome or Microsoft Edge recommended for browser microphone input and natural voices. Firefox works via recording + Gemini transcription. Plain Chromium usually lacks Google's speech-recognition keys.
- A working microphone and output device (PipeWire, PulseAudio or ALSA).

Optional dependencies:

- `poppler` / `poppler-utils` — PDF text extraction (`search_in_files`, `read_file`).
- `piper` and `aplay` — optional better local voice when `NIGHTABYSS_PIPER_MODEL` is set.
- `requirements-gmail.txt` / `requirements-calendar.txt` — only for the Google integrations.

## Install

```bash
git clone https://github.com/fitsedev/NightAbyssAgent.git
cd NightAbyssAgent

python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

cp .env.example .env
chmod 600 .env
nano .env          # set GEMINI_API_KEY (and any optional settings)
```

Get a key from <https://aistudio.google.com/apikey>. Do not enable billing. `.env` is already ignored by Git; keep it readable only by your user.

Verify the import and configuration:

```bash
./nightabyss.sh doctor
./nightabyss.sh test
```

### Upgrading from JARVIS Cloud Starter

NightAbyssAgent is the renamed successor of JARVIS Cloud Starter. Legacy names are handled on first start:

- Existing data (`~/.local/share/jarvis`), OAuth files (`~/.config/jarvis`) and the old `jarvis.sqlite3` database are copied to the new `nightabyss` locations if the new locations do not exist. Old folders are left untouched. Stop the old server before upgrading.
- Old `.env` variables (`JARVIS_*`) are still read as fallbacks. Rename them to `NIGHTABYSS_*` when convenient (for example `JARVIS_PORT` → `NIGHTABYSS_PORT`, `JARVIS_MODEL` → `NIGHTABYSS_MODEL`).
- A legacy `JARVIS_PERSONA.md` is copied to `NIGHTABYSS_PERSONA.md` the first time personalization is loaded; the old file is not deleted.
- Old `jarvis.service`, `jarvis-clap.service`, `jarvis-whistle.service` units and the old `jarvis` command are not renamed automatically. Install the new `nightabyss` command/units with the scripts below, and remove the old units if you no longer use them.

## Configure

All settings are environment variables read from `.env` (a real shell environment variable also works). Copy `.env.example` to `.env` and edit as needed.

| Variable | Purpose | Default |
|---|---|---|
| `GEMINI_API_KEY` | Google AI Studio key (required) | — |
| `NIGHTABYSS_MODEL` | Gemini model available on the Free Tier | `gemini-3.1-flash-lite` |
| `NIGHTABYSS_PERSONA` | `nightabyss` (dry butler) or `plain` | `nightabyss` |
| `NIGHTABYSS_USER` | Name used in the terminal greeting | unset |
| `NIGHTABYSS_MEMORY` | `on` / `off` for cross-session memory | `on` |
| `NIGHTABYSS_DAILY_LIMIT` | Request count for usage warnings | unset |
| `NIGHTABYSS_ROOTS` | Allowed folders, `:`-separated; first root receives created files | `~/NightAbyssFiles` |
| `NIGHTABYSS_VAULT` | Optional Obsidian vault (also an allowed folder; `/export` target) | unset |
| `NIGHTABYSS_PORT` | Web port for `main.py web`, `nightabyss` helpers and wake listeners | `8765` |
| `NIGHTABYSS_PIPER_MODEL` | Optional Piper `.onnx` model path | unset |
| `NIGHTABYSS_PIPER_RATE` | Piper sample rate (terminal playback) | `22050` |
| `NIGHTABYSS_GMAIL_CREDENTIALS` | Gmail OAuth Desktop client JSON | `~/.config/nightabyss/gmail/credentials.json` |
| `NIGHTABYSS_GMAIL_TOKEN` | Gmail token file | `~/.config/nightabyss/gmail/token.json` |
| `NIGHTABYSS_CALENDAR_CREDENTIALS` | Calendar OAuth client JSON | `NIGHTABYSS_GMAIL_CREDENTIALS` or the same default |
| `NIGHTABYSS_CALENDAR_TOKEN` | Calendar token file | `~/.config/nightabyss/calendar/token.json` |

Voice and wake-trigger tuning variables are documented in [docs/WAKE_TRIGGERS.md](docs/WAKE_TRIGGERS.md).

## Run NightAbyssAgent

Activate the environment first in every new terminal (`source .venv/bin/activate`), or use `./nightabyss.sh`:

```bash
python main.py                 # terminal mode
python main.py web             # browser mode -> http://127.0.0.1:8765
python main.py web --open      # start and open the page
python main.py web --port 8780 # different port
```

`./nightabyss.sh cli`, `./nightabyss.sh web`, `./nightabyss.sh web --open` and `./nightabyss.sh test` are convenience wrappers around the same commands.

Useful terminal commands (type `/help` for the full list):

- Navigation and diagnostics: `/help`, `/model`, `/clear`, `/doctor`, `/usage`, `/exit`
- Safety and style: `/writes on|off`, `/persona nightabyss|plain`, `/voice on|off`, `/roots`, `/apply <id>`, `/discard <id>`, `/undo`
- Local file commands (no model request): `/ls`, `/find`, `/grep`, `/show`, `/open`
- Memory and context: `/memory`, `/remember`, `/correct`, `/confirm`, `/forget`, `/profile`, `/context`, `/audit`, `/history`
- Everyday tools: `/todo`, `/brief`, `/activity`, `/settings`, `/backup`, `/export`, `/wipe`

## Browser pages

| Page | URL | Purpose |
|---|---|---|
| Voice | `http://127.0.0.1:8765/` | Hands-free and push-to-talk voice conversation |
| Text | `http://127.0.0.1:8765/text` | Typing, microphone, voice replies, tools, previews |
| Personalization | `http://127.0.0.1:8765/personal` | Edit persona/profile/truth documents, manage memories, import/export, context inspector |

Both chat pages share one conversation and one server. Browser permissions: allow the microphone when prompted; use exactly `127.0.0.1` or `localhost` (not a LAN IP) so the page is a secure context. The server binds to loopback only.

In the text page, the tools row contains **Voice** (spoken replies via the local engine), **Writes**, **Persona**, **Settings** and a **More** menu with Stop voice, Clear context, Doctor, Undo, Memory, Activity, Brief, Backup, Export and personalization links. File previews and plans open in the right-hand dock.

## Voice and speech

### Voice page (`/`)

- Tap the core, press **Space**, or press **MIC** to talk. Tap again to finish early. **Esc** stops speech and returns to idle.
- **HANDS-FREE** keeps listening after each reply and closes the microphone while NightAbyssAgent speaks so it does not hear itself.
- The **VOICE** button cycles `BROWSER` → `LOCAL (ROBOT)` → `OFF`. Automatic mode (the initial setting) chooses browser voices when available and falls back to local espeak automatically if browser speech errors or does not start within 3 seconds. The fallback preference is remembered.
- **VOICE CHECK** tests the server, local TTS engine, microphone level and a test phrase, and reports the failure instead of failing silently.
- Say "text mode" or click the chat tab to switch pages. Use the sleep phrases (`close`, `sleep`, `goodbye`, `shut down`) to end hands-free listening.
- Word-by-word highlighting follows the spoken text. The playback is a direct audio element, not a Web Audio graph, so it works even when Chrome blocks an `AudioContext` created after an asynchronous fetch.

### Text page (`/text`)

- Type a message or use **Mic**. In Chrome/Edge, echo cancellation is not needed because speech recognition is built in; in Firefox or browsers without `SpeechRecognition`, the page records until you pause and posts the clip to `/api/stt`.
- Tick **Voice** to read replies aloud. The text page uses the local server voice (`espeak-ng`, or Piper if configured). If playback is blocked by autoplay rules, tap **Mic** once and resend.

### Speech engines and privacy

- **Browser voices (Chrome/Edge):** natural-sounding, but Google's online voices send reply text to Google and need network access. Some Linux setups list voices that never become audible; switch to LOCAL if that happens.
- **Local voice:** `espeak-ng` on your machine; offline and always available. Optional Piper gives a better voice when configured.
- **Speech recognition:** Chrome/Edge send microphone audio to Google's speech service. Firefox mode records a short clip and sends it to Gemini (`/api/stt`), consuming one free-tier request per utterance. Neither page saves audio to disk.

## Files, writes and safety

NightAbyssAgent may only touch folders listed in `NIGHTABYSS_ROOTS` (default `~/NightAbyssFiles`, created on demand) plus `NIGHTABYSS_VAULT` if set. Add or remove roots from the terminal:

```bash
/roots
/roots add ~/Documents
/roots remove ~/Documents
/roots add ~ confirm-home   # explicitly allow your whole home folder
```

The browser and the model cannot change roots. Always blocked, even inside an allowed root: hidden files/folders, names containing `password`, `secret`, `token`, `.key`, `.pem`, `id_rsa`, `.kdbx`, system folders and `/`.

- **Read tools:** `list_folder`, `find_files`, `search_in_files`, `read_file` (text goes to Gemini), `show_file` (preview on screen without sending contents to Gemini).
- **Create:** `create_file` writes a new file under `<first root>/nightabyss-created/` with confirmation; it never overwrites.
- **Reorganize:** the model can only propose a plan (mkdir / move / rename / trash). A plan is applied only by you (browser Apply button or CLI `/apply <id>`). Trash moves to `<root>/.nightabyss-trash/<timestamp>/`; **Undo** reverses the latest applied plan.
- **Approval dialogs:** any unanswered dialog is treated as denied after 120 seconds. Writes are off after every restart.

## Personalization and memory

Open `http://127.0.0.1:8765/personal` or use `/profile`, `/memory`, `/context` and `/audit` in the terminal.

- **Documents** live in `~/.local/share/nightabyss/personal/` (directory `0700`, files `0600`): `NIGHTABYSS_PERSONA.md`, `TRUTH_AND_TRUST.md`, `USER_PROFILE.md`, `PROJECT_CONTEXT.md`, `MEMORY_POLICY.md`, and `MASTER_CONTEXT.md` after an import. Optional imported legacy master-context files are copied to `MASTER_CONTEXT.md` on first read.
- **Memories** live in SQLite with category, provenance, confirmation, confidence, project, scope, cloud eligibility and state. Delete wipes content and keeps a one-way tombstone; earlier exports/backups may still contain it.
- **Only relevant, cloud-eligible context** is sent with each request. Inspect exactly what was sent under **Personalization → CONTEXT USED** or `/context`.
- **Import/export:** `/memory export` and the Personalization page create unencrypted JSON backups; imports are previewed before applying. `/profile import <file>` splits a master context document into reviewable, historical memories and previews before saving.
- Secrets and instruction-override text are filtered from memories and imports; the code enforces permissions regardless of document text.

Full data flow, controls and limitations: [docs/PERSONALIZATION.md](docs/PERSONALIZATION.md).

## Optional Google integrations

Both integrations are off until you create credentials. They never bundle credentials, and they treat mail and calendar text as untrusted external data.

### Gmail (read-only)

Tools: `gmail_check_unread`, `gmail_list_recent`, `gmail_search`, `gmail_get_email`.

1. In the Google Cloud Console, create/select a project and enable the **Gmail API**.
2. Configure an OAuth consent screen and add your Google account as a test user (External/Testing is fine for personal use).
3. Create an OAuth client ID of type **Desktop app** and download the JSON.
4. Save it as `~/.config/nightabyss/gmail/credentials.json` (`chmod 600`), or point `NIGHTABYSS_GMAIL_CREDENTIALS` to it.
5. Install the optional dependencies and restart NightAbyssAgent:

   ```bash
   .venv/bin/pip install -r requirements-gmail.txt
   ```

6. Ask NightAbyssAgent about unread or recent mail. A browser opens for Google consent; the token is stored at `~/.config/nightabyss/gmail/token.json` (`chmod 600`).

Gmail access uses the read-only scope. NightAbyssAgent cannot send, delete, label or archive messages.

### Google Calendar

Tools: `calendar_list_upcoming`, `calendar_search_events`, `calendar_get_event`, `calendar_create_event`, `calendar_update_event`.

1. Enable the **Google Calendar API** in the same Google Cloud project.
2. Reuse the Desktop OAuth client JSON at `~/.config/nightabyss/gmail/credentials.json` (or set `NIGHTABYSS_CALENDAR_CREDENTIALS`).
3. Install the optional dependencies:

   ```bash
   .venv/bin/pip install -r requirements-calendar.txt
   ```

4. Ask NightAbyssAgent what is on your calendar and approve the consent screen. The token is saved at `~/.config/nightabyss/calendar/token.json` (`chmod 600`).

Calendar uses the `calendar.events.owned` scope. Events are shown in the preview panel; creating or updating requires **Writes on** and opens a confirmation popup with exact details (`YES — SAVE` / `NO — CANCEL`). Start/end times must include a timezone offset, e.g. `2026-10-24T09:00:00+03:00`.

## Wake triggers: clap and whistle

Optional background listeners wake NightAbyssAgent from a sleeping voice page, or start the server and open Chrome at `/voice?wake=1` if needed.

```bash
# With the server running (or let the listener start it):
.venv/bin/python clap_listener.py       # double finger-snap
.venv/bin/python whistle_listener.py    # sustained whistle
```

Both listeners use the system default input device, load `.env` from the project folder, detect without recording audio, and use port `8765` unless `NIGHTABYSS_PORT` is set. Find a device index with:

```bash
.venv/bin/python -c "import sounddevice as sd; print(sd.query_devices())"
```

Set `NIGHTABYSS_CLAP_DEVICE` or `NIGHTABYSS_WHISTLE_DEVICE` in `.env` to pick a specific microphone, and `NIGHTABYSS_CHROME_BIN` if Chrome is not on `PATH`. systemd user units are provided in `systemd/nightabyss-clap.service` and `systemd/nightabyss-whistle.service`; edit their paths if you cloned the project somewhere other than `~/NightAbyssAgent`.

Full instructions, tuning variables and troubleshooting: [docs/WAKE_TRIGGERS.md](docs/WAKE_TRIGGERS.md).

## Autostart and launcher

Install a `nightabyss` command and optional systemd user service:

```bash
bash install-commands.sh              # installs ~/.local/bin/nightabyss + enables web server at login
bash install-commands.sh --no-enable  # install without enabling at login
bash install-commands.sh --uninstall  # remove command and service (project/data untouched)
```

Then in a new terminal:

| Command | Action |
|---|---|
| `nightabyss web on` | Start the web server and open it in a dedicated Chrome app window |
| `nightabyss web off` | Stop the server and close that Chrome window |
| `nightabyss web status` | Show service status and whether it starts at login |
| `nightabyss web enable` / `disable` | Enable/disable the server at login |
| `nightabyss cli on` / `off` / `status` | Run or stop the terminal assistant from another terminal |

Alternatives: `bash install-autostart.sh` installs an XDG/Chrome autostart flow, and `bash install-launcher.sh` adds a desktop application entry. Logs: `journalctl --user -u nightabyss -f`. The dedicated Chrome profile is `~/.local/share/nightabyss-chrome-profile`; microphone permission is granted inside that window once.

For a tiling window manager such as Hyprland, add the launcher to your compositor config instead of relying on XDG autostart:

```lua
hl.on("hyprland.start", function()
  hl.exec_cmd("/home/YOU/.local/bin/nightabyss web on")
end)
```

Older `.conf` configs: `exec-once = /home/YOU/.local/bin/nightabyss web on`.

## Tests

```bash
./nightabyss.sh test
# or
python -m unittest discover -s tests -v
```

The suite uses a throwaway `HOME`, a fake model provider and no network. It covers path safety, symlink/escape checks, the write gate, plan validation and undo, memory filtering, personalization import/export, retrieval evaluation, web origin/token/host checks, Gmail/Calendar foundation contracts and wake detectors. To run the retrieval quality report alone:

```bash
python -m unittest tests.test_retrieval_eval -v
```

The current baseline on the synthetic labeled set is `P@4=0.82`, `R@4=0.86`, unrelated leakage `0.00`. Keep these values from regressing when changing retrieval.

## Privacy and security

- **Local by default:** the database, personalization documents, settings, history, notes and backups live under `~/.local/share/nightabyss/`; `.env` stays in the project folder with mode `600` and is ignored by Git.
- **Network use:** chat text, selected context, tool results you trigger, and audio you record are sent to Google Gemini. Gmail/Calendar requests go to Google APIs. Nothing else leaves the machine.
- **Free tier terms:** Google may use Free Tier content to improve its products. Do not put secrets, passwords, private keys or sensitive personal data into chat, memories, documents or imported files.
- **No shell or app control:** there is no shell tool, screenshot tool, file-upload tool or app launcher exposed to the model. `list_directory` returns names only.
- **Web security:** binds to `127.0.0.1`, validates `Host` and `Origin` on POST, requires a random per-run token, sends no CORS headers, enforces CSP, and renders model output as plain text/DOM nodes (never raw HTML). File preview URLs are restricted to trusted local previews.
- **Stateful operations:** writes need two independent conditions (Writes on and a human confirmation); plans can be applied only once and only by a human; undo restores the prior state; deletes go to a trash folder.
- **Action honesty:** tool outcomes are classified from the tool's own result; if the model claims an action that no tool confirmed, NightAbyssAgent appends an Action report.
- **Never expose the server:** do not bind to `0.0.0.0` or put it behind an unauthenticated reverse proxy. It is designed for loopback use only.

## Project structure

```text
main.py                 Entry point (CLI or web server)
nightabyss_core.py          Brain, config, tool registry, permission gate, usage
context.py              Per-request prompt assembly and context selection
memory.py               Structured memories, audit log, usage tables
personal.py             Private Markdown documents (atomic, versioned)
personal_api.py         JSON API shared by the web page and tests
master.py               Master-context import and classification
files.py                Safe file tools, plans, trash and undo
speech.py               Local TTS (espeak-ng / Piper) used by CLI and /api/tts
web.py                  Loopback HTTP server and security checks
web/                    Voice, text and personalization pages
cli.py                  Terminal UI
clap_listener.py        Double-snap wake listener
whistle_listener.py     Sustained-whistle wake listener
snap_detector.py        Snap signal detector
whistle_detector.py     Whistle signal detector
integrations/           Optional Gmail and Google Calendar OAuth/tools
templates/              Neutral personalization templates
docs/                   Personalization and wake-trigger documentation
systemd/                Example user units for wake listeners
tests/                  Offline safety, personalization and integration tests
.env.example            Configuration template
TROUBLESHOOTING.md      Setup and runtime troubleshooting guide
```

## Troubleshooting

Start with [TROUBLESHOOTING.md](TROUBLESHOOTING.md). It covers installation and Python environment errors, `.env` and permissions, port conflicts, 403/token errors, model and quota errors, silent replies (browser vs. local TTS), microphone problems, Firefox, Gmail/Calendar OAuth, wake listeners, systemd and testing.

Quick checks:

```bash
./nightabyss.sh doctor
./nightabyss.sh test
curl -s http://127.0.0.1:8765/ >/dev/null && echo "server is up"
```

If a reply looks like nothing happened, open the browser console or run the CLI `/doctor`; NightAbyssAgent surfaces setup errors in banners/messages rather than failing silently.

## Known limitations

- Free-tier models and quotas change; choose a model from the official Free Tier list and update `NIGHTABYSS_MODEL` if needed.
- Retrieval is keyword-based. It can miss synonyms with no shared words and occasionally pull in a loosely related memory; the context inspector shows why each item was selected.
- Browser speech recognition and browser voices depend on the browser vendor and network. Local `espeak-ng` is the reliable fallback; use Chrome/Edge for built-in recognition.
- Voice paths are tested in headless Chrome and simulated DOM tests; actual microphone/audio hardware varies by system. Run **VOICE CHECK** when something is silent.
- Tool calls, Firefox voice clips, `/doctor` and voice transcriptions can consume extra free-tier requests; watch the usage badge and set `NIGHTABYSS_DAILY_LIMIT`.
- The application cannot force a model to follow persona wording perfectly; it can enforce permissions, data boundaries, action statuses and what is sent.
- Backups and exports are not encrypted; deleted memories remain in older backups until you delete those files.
