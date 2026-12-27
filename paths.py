"""Filesystem locations shared by all modules (so tests can re-point them at a temp directory)."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "templates"
DATA_DIR = Path.home() / ".local" / "share" / "jarvis"


def set_data_dir(path):
    global DATA_DIR
    DATA_DIR = Path(path)


def personal_dir():
    return DATA_DIR / "personal"
