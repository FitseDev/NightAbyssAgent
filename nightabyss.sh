#!/usr/bin/env bash
# Launcher:  ./nightabyss.sh [cli|web|test|doctor] [extra args]
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
[ -d .venv ] || { echo "No .venv yet. Run: python -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements.txt"; exit 1; }
# shellcheck disable=SC1091
source .venv/bin/activate
case "${1:-cli}" in
  cli)    exec python main.py ;;
  web)    shift; exec python main.py web "$@" ;;
  test)   exec python -m unittest discover -s tests -v ;;
  doctor) exec python -c "import main" && echo "imports ok" ;;
  *)      echo "Usage: ./nightabyss.sh [cli|web [--open] [--port N]|test|doctor]"; exit 2 ;;
esac
