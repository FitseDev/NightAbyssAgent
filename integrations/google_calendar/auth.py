"""Google Calendar OAuth with a separate, owner-only token file.

The existing Gmail Desktop OAuth client JSON can be reused; the Gmail token is
never read or overwritten. Calendar uses a narrow writable scope for events on
calendars the signed-in user owns. Older read-only Calendar tokens trigger a new
consent flow; the old token is not deleted before successful authorization.
"""
import json
import os
from pathlib import Path

from .errors import CalendarNotConfiguredError

SCOPES = ["https://www.googleapis.com/auth/calendar.events.owned"]
DEFAULT_CLIENT = Path.home() / ".config" / "nightabyss" / "gmail" / "credentials.json"
DEFAULT_TOKEN = Path.home() / ".config" / "nightabyss" / "calendar" / "token.json"


def credential_paths() -> tuple[Path, Path]:
    client = Path(
        os.getenv("NIGHTABYSS_CALENDAR_CREDENTIALS")
        or os.getenv("NIGHTABYSS_GMAIL_CREDENTIALS")
        or str(DEFAULT_CLIENT)
    ).expanduser()
    token = Path(os.getenv("NIGHTABYSS_CALENDAR_TOKEN") or str(DEFAULT_TOKEN)).expanduser()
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


def _token_has_required_scopes(token_path: Path) -> bool:
    """Read the saved granted scopes before loading credentials; never assume them."""
    try:
        data = json.loads(token_path.read_text(encoding="utf-8"))
        saved = set(data.get("scopes") or data.get("granted_scopes") or [])
        return set(SCOPES).issubset(saved)
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def get_credentials():
    client_path, token_path = credential_paths()
    if not client_path.is_file():
        raise CalendarNotConfiguredError(
            "Google Calendar OAuth is not configured. Reuse the Desktop OAuth client JSON at "
            f"{client_path}, or set NIGHTABYSS_CALENDAR_CREDENTIALS. No calendar data was changed."
        )

    _secure_dir(token_path.parent)
    _secure_file(client_path)
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise CalendarNotConfiguredError(
            "Google Calendar dependencies are missing. Install requirements-calendar.txt "
            "inside the NightAbyssAgent .venv."
        ) from exc

    creds = None
    if token_path.is_file():
        _secure_file(token_path)
        if _token_has_required_scopes(token_path):
            try:
                creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
            except (ValueError, OSError):
                creds = None
        # If this is the previous calendar.readonly token, reauthorization is
        # required. Keep that file untouched until the new flow succeeds.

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
            creds = flow.run_local_server(
                host="127.0.0.1", port=0, open_browser=True, prompt="consent"
            )
        except Exception as exc:
            raise CalendarNotConfiguredError(
                "Google Calendar authorization did not complete. Add the writable Calendar scope "
                "in Google Cloud Data Access, enable the Calendar API, and retry."
            ) from exc

    _secure_dir(token_path.parent)
    tmp = token_path.with_suffix(token_path.suffix + ".tmp")
    tmp.write_text(creds.to_json(), encoding="utf-8")
    _secure_file(tmp)
    os.replace(tmp, token_path)
    _secure_file(token_path)
    return creds
