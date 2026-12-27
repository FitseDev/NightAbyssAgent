#!/usr/bin/env bash
# Waits for the JARVIS server, then opens it in Google Chrome as an app window.
PORT="${JARVIS_PORT:-8765}"
URL="http://127.0.0.1:${PORT}/"
up=""
for _ in $(seq 1 90); do
  if (echo > "/dev/tcp/127.0.0.1/${PORT}") 2>/dev/null; then up=1; break; fi
  sleep 1
done
[ -n "$up" ] || { echo "JARVIS server did not start on port ${PORT}. Check: journalctl --user -u jarvis" >&2; exit 1; }
for b in google-chrome-stable google-chrome chromium; do
  if command -v "$b" >/dev/null 2>&1; then exec "$b" --app="$URL"; fi
done
echo "Chrome not found. Install it (AUR: google-chrome) or open $URL yourself." >&2
exit 1
