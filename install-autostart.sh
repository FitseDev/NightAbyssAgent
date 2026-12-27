#!/usr/bin/env bash
# Starts the NightAbyssAgent server automatically when you log in (systemd user service) and opens it in Chrome.
#   ./install-autostart.sh                 install both
#   ./install-autostart.sh --no-browser    only the background server
#   ./install-autostart.sh --uninstall     remove everything
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
UNIT="$HOME/.config/systemd/user/nightabyss.service"
DESK="$HOME/.config/autostart/nightabyss-chrome.desktop"

if [ "${1:-}" = "--uninstall" ]; then
  systemctl --user disable --now nightabyss.service 2>/dev/null || true
  rm -f "$UNIT" "$DESK"; systemctl --user daemon-reload 2>/dev/null || true
  echo "Removed the NightAbyssAgent service and Chrome autostart."; exit 0
fi

[ -x "$HERE/.venv/bin/python" ] || { echo "No .venv found. Create it first (see README)."; exit 1; }
[ -f "$HERE/.env" ] || { echo "No .env found. Copy .env.example to .env and add your key first."; exit 1; }
case "$HERE" in *" "*) echo "The project path contains a space; move it to a path without spaces first."; exit 1;; esac

mkdir -p "$(dirname "$UNIT")"
cat > "$UNIT" << UNIT_EOF
[Unit]
Description=NightAbyssAgent local assistant (web)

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
systemctl --user daemon-reload
systemctl --user enable --now nightabyss.service
echo "Server service installed and started (logs: journalctl --user -u nightabyss -f)."

if [ "${1:-}" != "--no-browser" ]; then
  chmod +x "$HERE/open-nightabyss.sh"
  mkdir -p "$(dirname "$DESK")"
  cat > "$DESK" << DESK_EOF
[Desktop Entry]
Type=Application
Name=NightAbyssAgent (Chrome)
Exec=$HERE/open-nightabyss.sh
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=3
DESK_EOF
  echo "Chrome autostart installed: $DESK"
  echo "Tiling WM (Hyprland/i3/sway)? XDG autostart may not run there. Add this to your config instead:"
  echo "  $HERE/open-nightabyss.sh"
fi
