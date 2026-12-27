#!/usr/bin/env python3
"""JARVIS Cloud Starter - run in the terminal or in your browser.

  python main.py            terminal mode
  python main.py web        browser mode (http://127.0.0.1:8765)
"""

from dotenv import load_dotenv
load_dotenv()

import argparse
import os

from google import genai

import files  # noqa: F401  (registers the file tools)
import jarvis_core as core


def main():
    ap = argparse.ArgumentParser(description="JARVIS Cloud Starter")
    sub = ap.add_subparsers(dest="mode")
    sub.add_parser("cli", help="terminal mode (default)")
    w = sub.add_parser("web", help="browser mode")
    w.add_argument("--port", type=int, default=int(os.getenv("JARVIS_PORT", "8765")))
    w.add_argument("--open", action="store_true", help="open the page in your default browser")
    args = ap.parse_args()

    key, model = core.load_config()
    core.open_db()
    brain = core.Brain(genai.Client(api_key=key), model)
    try:
        if args.mode == "web":
            import web
            web.serve(brain, args.port, args.open)
        else:
            try:
                import cli
            except ImportError as e:
                raise SystemExit(f"{e}\nInstall the terminal UI library:  python -m pip install -r requirements.txt")
            cli.run_cli(brain)
    finally:
        core.close_db()


if __name__ == "__main__":
    main()
