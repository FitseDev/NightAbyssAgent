#!/usr/bin/env bash
# Installs the `nightabyss` command (web/cli on|off|status), a login service for the web server, and PATH setup.
#   bash install-commands.sh              install
#   bash install-commands.sh --no-enable  install but don't start the web server at login
#   bash install-commands.sh --uninstall  remove everything this script created
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BIN="$HOME/.local/bin"; UNIT="$HOME/.config/systemd/user/nightabyss.service"

if [ "${1:-}" = "--uninstall" ]; then
  systemctl --user disable --now nightabyss.service 2>/dev/null || true
  rm -f "$BIN/nightabyss" "$BIN/nightabyss-cli-session" "$UNIT"; systemctl --user daemon-reload 2>/dev/null || true
  echo "Removed the nightabyss command and service (your project and data are untouched)."; exit 0
fi
[ -x "$HERE/.venv/bin/python" ] || { echo "No .venv in $HERE. Create it first (see README)."; exit 1; }
[ -f "$HERE/.env" ] || { echo "No .env in $HERE. Copy .env.example to .env and add your key first."; exit 1; }
case "$HERE" in *" "*) echo "The project path contains a space; move it to a path without spaces."; exit 1;; esac
mkdir -p "$BIN" "$(dirname "$UNIT")" "$HOME/.local/state/nightabyss" "$HOME/.local/share"

cat > "$UNIT" << UNIT_EOF
[Unit]
Description=NightAbyssAgent Web Assistant

[Service]
Type=simple
WorkingDirectory=$HERE
ExecStart=$HERE/.venv/bin/python $HERE/main.py web --port 8765
Restart=on-failure
RestartSec=3
NoNewPrivileges=true

[Install]
WantedBy=default.target
UNIT_EOF

# ---- interactive CLI wrapper: keeps a PID file so `nightabyss cli off` can stop it from another terminal ----
cat > "$BIN/nightabyss-cli-session" << 'PY_EOF'
#!/usr/bin/env python3
import signal
import subprocess
import sys
from pathlib import Path

project = Path("@PROJECT@")
main, python = project / "main.py", project / ".venv/bin/python"
state = Path.home() / ".local/state/nightabyss"
pidfile = state / "cli.pid"


def is_cli(pid):
    try:
        args = [a.decode(errors="replace") for a in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if a]
        return str(main) in args and "web" not in args[args.index(str(main)) + 1:]
    except (OSError, ValueError):
        return False


state.mkdir(parents=True, exist_ok=True)
if pidfile.exists():
    try:
        old = int(pidfile.read_text().strip())
        if is_cli(old):
            print(f"NightAbyssAgent CLI is already running (PID {old}).")
            sys.exit(1)
    except (ValueError, OSError):
        pass
    pidfile.unlink(missing_ok=True)
if not python.is_file() or not main.is_file():
    print("NightAbyssAgent project or virtual-environment Python not found.")
    sys.exit(1)

child = subprocess.Popen([str(python), str(main)], cwd=project)
signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches the CLI itself; the wrapper just waits
pidfile.write_text(str(child.pid))
try:
    code = child.wait()
finally:
    try:
        if pidfile.read_text().strip() == str(child.pid):
            pidfile.unlink(missing_ok=True)
    except OSError:
        pass
sys.exit(code or 0)
PY_EOF

# ---- the main command ----
cat > "$BIN/nightabyss" << 'BASH_EOF'
#!/usr/bin/env bash
set -u
PROJECT="@PROJECT@"; MAIN="$PROJECT/main.py"; SERVICE="nightabyss.service"
PORT="${NIGHTABYSS_PORT:-8765}"; URL="http://127.0.0.1:$PORT"
PROFILE="$HOME/.local/share/nightabyss-chrome-profile"; PIDFILE="$HOME/.local/state/nightabyss/cli.pid"

usage() { cat << 'EOF'
NightAbyssAgent controls:
  nightabyss web on | off | status     start (and open in Chrome) / stop / check the web server
  nightabyss web enable | disable      start the web server at every login / don't
  nightabyss cli on | off | status     start / stop / check the terminal assistant
EOF
}
find_chrome() {
  if [ -n "${NIGHTABYSS_CHROME:-}" ] && [ -x "$NIGHTABYSS_CHROME" ]; then echo "$NIGHTABYSS_CHROME"; return 0; fi
  for b in google-chrome-stable google-chrome; do command -v "$b" && return 0; done; return 1
}
cli_pid() {  # prints the PID if the pid file points at a live NightAbyssAgent CLI (never the web server)
  [ -f "$PIDFILE" ] || return 1
  local pid cmd; pid="$(cat "$PIDFILE" 2>/dev/null || true)"
  [[ "$pid" =~ ^[0-9]+$ ]] && [ -r "/proc/$pid/cmdline" ] || return 1
  cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
  [[ "$cmd" == *"$MAIN"* && "$cmd" != *"$MAIN web"* ]] || return 1
  echo "$pid"
}

[ $# -eq 2 ] || { usage; exit 2; }
case "$1:$2" in
  web:on)
    CHROME="$(find_chrome)" || { echo "Google Chrome not found. Install it (AUR: google-chrome); plain Chromium lacks speech recognition."; exit 1; }
    systemctl --user start "$SERVICE" || { echo "Could not start NightAbyssAgent. Check: journalctl --user -u $SERVICE -n 40"; exit 1; }
    ready=0
    for _ in $(seq 1 30); do (echo > "/dev/tcp/127.0.0.1/$PORT") >/dev/null 2>&1 && { ready=1; break; }; sleep 1; done
    [ "$ready" -eq 1 ] || { echo "NightAbyssAgent did not respond on port $PORT."; journalctl --user -u "$SERVICE" -n 25 --no-pager; exit 1; }
    mkdir -p "$PROFILE"
    if pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1; then echo "NightAbyssAgent Chrome window is already open."
    else
      # shellcheck disable=SC2086
      nohup "$CHROME" --user-data-dir="$PROFILE" --app="$URL" --no-first-run ${NIGHTABYSS_CHROME_FLAGS:-} >/dev/null 2>&1 </dev/null &
      echo "Opening NightAbyssAgent in Google Chrome: $URL"
    fi ;;
  web:off)
    pkill -TERM -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
    systemctl --user stop "$SERVICE"
    echo "NightAbyssAgent web server stopped and its Chrome window closed." ;;
  web:status)
    systemctl --user status "$SERVICE" --no-pager
    echo "Starts at login: $(systemctl --user is-enabled "$SERVICE" 2>/dev/null || echo disabled)" ;;
  web:enable)  systemctl --user enable "$SERVICE" && echo "NightAbyssAgent web server will start at every login." ;;
  web:disable) systemctl --user disable "$SERVICE" && echo "NightAbyssAgent web server will NOT start at login (it keeps running until 'nightabyss web off')." ;;
  cli:on) exec "$HOME/.local/bin/nightabyss-cli-session" ;;
  cli:off)
    pid="$(cli_pid)" || { rm -f "$PIDFILE"; echo "NightAbyssAgent CLI is not running."; exit 0; }
    kill -INT "$pid"
    for _ in 1 2 3 4; do sleep 0.5; kill -0 "$pid" 2>/dev/null || { echo "NightAbyssAgent CLI stopped."; exit 0; }; done
    kill -TERM "$pid"; echo "NightAbyssAgent CLI did not quit on interrupt (it was busy); terminated it." ;;
  cli:status)
    if pid="$(cli_pid)"; then echo "NightAbyssAgent CLI is running (PID $pid)."; else echo "NightAbyssAgent CLI is not running."; fi ;;
  *) usage; exit 2 ;;
esac
BASH_EOF
sed -i "s|@PROJECT@|$HERE|g" "$BIN/nightabyss" "$BIN/nightabyss-cli-session"
chmod +x "$BIN/nightabyss" "$BIN/nightabyss-cli-session"

# PATH for future terminals (zsh or bash)
RC="$HOME/.bashrc"; case "${SHELL:-}" in */zsh) RC="$HOME/.zshrc";; esac
grep -qs '\.local/bin' "$RC" || printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$RC"

systemctl --user daemon-reload
if [ "${1:-}" != "--no-enable" ]; then systemctl --user enable nightabyss.service; fi
echo "Installed. Open a NEW terminal (or run: export PATH=\"\$HOME/.local/bin:\$PATH\"), then try:  nightabyss web on"
