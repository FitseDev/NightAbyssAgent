#!/usr/bin/env bash
# Waits for the NightAbyssAgent server, then opens it in Google Chrome as an app window.
PORT="${NIGHTABYSS_PORT:-${JARVIS_PORT:-}}"
if [ -z "$PORT" ] && [ -f .env ]; then
  PORT="$(sed -n 's/^[[:space:]]*\(NIGHTABYSS_PORT\|JARVIS_PORT\)=//p' .env | tail -n 1 | tr -d '\"\047[:space:]')"
fi
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}/"
up=""
for _ in $(seq 1 90); do
  if (echo > "/dev/tcp/127.0.0.1/${PORT}") 2>/dev/null; then up=1; break; fi
  sleep 1
done
[ -n "$up" ] || { echo "NightAbyssAgent server did not start on port ${PORT}. Check: journalctl --user -u nightabyss" >&2; exit 1; }
for b in google-chrome-stable google-chrome chromium; do
  if command -v "$b" >/dev/null 2>&1; then exec "$b" --app="$URL"; fi
done
echo "Chrome not found. Install it (AUR: google-chrome) or open $URL yourself." >&2
exit 1
