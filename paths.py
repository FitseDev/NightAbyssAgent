"""Filesystem locations and startup compatibility helpers shared by all modules."""
import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "templates"
DATA_DIR = Path.home() / ".local" / "share" / "nightabyss"

ENV_PREFIX = "NIGHTABYSS_"
LEGACY_ENV_PREFIX = "JARVIS_"


def set_data_dir(path):
    global DATA_DIR
    DATA_DIR = Path(path)


def personal_dir():
    return DATA_DIR / "personal"


def apply_legacy_env():
    """Copy JARVIS_* environment variables to NIGHTABYSS_* when the new name is unset."""
    for key, value in list(os.environ.items()):
        if key.startswith(LEGACY_ENV_PREFIX) and len(key) > len(LEGACY_ENV_PREFIX):
            new_key = ENV_PREFIX + key[len(LEGACY_ENV_PREFIX):]
            if not os.environ.get(new_key):
                os.environ[new_key] = value


def load_env():
    """Load the project .env (if present) and apply legacy JARVIS_* aliases."""
    try:
        from dotenv import load_dotenv
        load_dotenv(BASE_DIR / ".env")
    except ImportError:
        pass
    apply_legacy_env()


def migrate_legacy(home=None):
    """Copy old JARVIS data/config to NightAbyss locations once; never delete the old files."""
    root = Path(home) if home is not None else Path.home()
    old_data = root / ".local" / "share" / "jarvis"
    new_data = root / ".local" / "share" / "nightabyss"
    if old_data.is_dir() and not new_data.exists():
        try:
            shutil.copytree(old_data, new_data)
        except OSError:
            pass
    old_db = new_data / "jarvis.sqlite3"
    new_db = new_data / "nightabyss.sqlite3"
    if old_db.is_file() and not new_db.exists():
        try:
            old_db.rename(new_db)
            for suffix in ("-wal", "-shm"):
                src, dst = new_data / f"jarvis.sqlite3{suffix}", new_data / f"nightabyss.sqlite3{suffix}"
                if src.exists() and not dst.exists():
                    src.rename(dst)
        except OSError:
            pass
    old_config = root / ".config" / "jarvis"
    new_config = root / ".config" / "nightabyss"
    if old_config.is_dir() and not new_config.exists():
        try:
            shutil.copytree(old_config, new_config)
            (new_config / "calendar" / "pending-write.json").unlink(missing_ok=True)
        except OSError:
            pass
