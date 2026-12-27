"""Google OAuth with Gmail read-only scope and owner-only local token storage.

Expected defaults:
  ~/.config/nightabyss/gmail/credentials.json
  ~/.config/nightabyss/gmail/token.json

No credentials are created or bundled by this module.
"""
import os
import stat
from pathlib import Path

from .errors import GmailNotConfiguredError

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
DEFAULT_DIR = Path.home() / ".config" / "nightabyss" / "gmail"


def credential_paths() -> tuple[Path, Path]:
    client = Path(os.getenv("NIGHTABYSS_GMAIL_CREDENTIALS", str(DEFAULT_DIR / "credentials.json"))).expanduser()
    token = Path(os.getenv("NIGHTABYSS_GMAIL_TOKEN", str(DEFAULT_DIR / "token.json"))).expanduser()
    return client, token


def _secure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.chmod(0o700)
    except OSError:
        pass


def _secure_file(path: Path) -> None:
    try:
        path.chmod(0o600)
    except OSError:
        pass


def get_credentials():
    """Load or create local OAuth credentials; all Google libraries are optional until used."""
    client_path, token_path = credential_paths()
    if not client_path.is_file():
        raise GmailNotConfiguredError(
            "Gmail is in Google mode but OAuth is not configured. Put your Google Desktop-app "
            f"OAuth JSON at {client_path}, or set NIGHTABYSS_GMAIL_CREDENTIALS. "
            "No Gmail connection was attempted."
        )

    _secure_dir(token_path.parent)
    _secure_file(client_path)
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise GmailNotConfiguredError(
            "Google OAuth dependencies are missing. Install requirements-gmail.txt in the NightAbyssAgent .venv."
        ) from exc

    creds = None
    if token_path.is_file():
        _secure_file(token_path)
        try:
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        except (ValueError, OSError):
            # Don't silently delete or overwrite a malformed token; the OAuth flow below may replace it
            # only after successful explicit browser authorization.
            creds = None

    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:
            creds = None

    if not creds or not creds.valid:
        try:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_path), SCOPES)
            creds = flow.run_local_server(host="127.0.0.1", port=0, open_browser=True, prompt="consent")
        except Exception as exc:
            raise GmailNotConfiguredError(
                "Google OAuth did not complete. Check the Desktop app credentials and try again."
            ) from exc

    _secure_dir(token_path.parent)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    _secure_file(token_path)
    return creds
