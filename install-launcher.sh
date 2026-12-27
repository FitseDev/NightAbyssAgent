#!/usr/bin/env bash
# Adds a `jarvis` command to ~/.local/bin and a "JARVIS" entry to your app menu. Safe to re-run; remove with --uninstall.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BIN="$HOME/.local/bin/jarvis"; DESK="$HOME/.local/share/applications/jarvis.desktop"
if [ "${1:-}" = "--uninstall" ]; then rm -f "$BIN" "$DESK"; echo "Removed."; exit 0; fi
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
chmod +x "$HERE/jarvis.sh"; ln -sf "$HERE/jarvis.sh" "$BIN"
cat > "$DESK" << DESKTOP
[Desktop Entry]
Type=Application
Name=JARVIS
Comment=Local voice assistant (opens in your browser)
Exec=$HERE/jarvis.sh web --open
Terminal=true
Icon=utilities-terminal
Categories=Utility;
DESKTOP
echo "Installed. Run 'jarvis' (terminal) or 'jarvis web --open'. Make sure ~/.local/bin is in your PATH."
