#!/usr/bin/env bash
# Adds a `nightabyss` command to ~/.local/bin and a "NightAbyssAgent" entry to your app menu. Safe to re-run; remove with --uninstall.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BIN="$HOME/.local/bin/nightabyss"; DESK="$HOME/.local/share/applications/nightabyss.desktop"
if [ "${1:-}" = "--uninstall" ]; then rm -f "$BIN" "$DESK"; echo "Removed."; exit 0; fi
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
chmod +x "$HERE/nightabyss.sh"; ln -sf "$HERE/nightabyss.sh" "$BIN"
cat > "$DESK" << DESKTOP
[Desktop Entry]
Type=Application
Name=NightAbyssAgent
Comment=Local voice assistant (opens in your browser)
Exec=$HERE/nightabyss.sh web --open
Terminal=true
Icon=utilities-terminal
Categories=Utility;
DESKTOP
echo "Installed. Run 'nightabyss' (terminal) or 'nightabyss web --open'. Make sure ~/.local/bin is in your PATH."
