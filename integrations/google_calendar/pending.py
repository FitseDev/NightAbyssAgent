"""Private pending Google Calendar writes with simple YES/NO confirmation."""
import json
import os
import re
import time
from pathlib import Path
from typing import Any

PENDING_PATH = Path.home() / ".config" / "nightabyss" / "calendar" / "pending-write.json"
PENDING_TTL_SECONDS = 600

_YES = {"yes", "yes please"}
_NO = {"no", "no thanks", "cancel", "cancel it"}


def answer_kind(answer: str) -> str:
    """Return yes/no only for a clear, standalone answer; everything else is unclear."""
    normalized = re.sub(r"[^a-z]+", " ", str(answer or "").casefold()).strip()
    if normalized in _YES:
        return "yes"
    if normalized in _NO:
        return "no"
    return "unclear"


def match_answer(actual_user_message: str, tool_answer: str) -> str:
    """Require the tool argument to match a clear answer in the actual latest user message."""
    actual = answer_kind(actual_user_message)
    supplied = answer_kind(tool_answer)
    if actual not in {"yes", "no"} or supplied != actual:
        raise ValueError("Review the Calendar draft, then reply YES to save it or NO to cancel it.")
    return actual


def _secure_parent() -> None:
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        PENDING_PATH.parent.chmod(0o700)
    except OSError:
        pass


def prepare(action: str, payload: dict[str, Any]) -> float:
    """Store one pending draft and return its expiry timestamp. No external event is changed."""
    if action not in {"create", "update"}:
        raise ValueError("Unsupported Calendar write action.")
    if not isinstance(payload, dict):
        raise ValueError("Calendar write draft must be an object.")
    expires_at = time.time() + PENDING_TTL_SECONDS
    record = {"version": 2, "action": action, "payload": payload, "expires_at": expires_at}
    _secure_parent()
    tmp = PENDING_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    os.replace(tmp, PENDING_PATH)
    try:
        PENDING_PATH.chmod(0o600)
    except OSError:
        pass
    return expires_at


def get_for_confirmation(answer: str) -> dict[str, Any]:
    """Return the pending draft only when passed a clear affirmative answer."""
    if answer_kind(answer) != "yes":
        raise ValueError("Reply YES to save the Calendar change or NO to cancel it.")
    try:
        if PENDING_PATH.is_symlink():
            raise ValueError("Pending Calendar write file is unsafe; prepare the action again.")
        record = json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("There is no pending Calendar write. Ask NightAbyssAgent to prepare the event again.") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Pending Calendar write is unreadable. Prepare the action again.") from exc
    if float(record.get("expires_at") or 0) < time.time():
        clear_pending()
        raise ValueError("The Calendar draft expired. Prepare the event again.")
    if record.get("action") not in {"create", "update"} or not isinstance(record.get("payload"), dict):
        raise ValueError("The pending Calendar draft is invalid. Prepare the action again.")
    return record


def clear_pending() -> None:
    try:
        if PENDING_PATH.is_symlink():
            PENDING_PATH.unlink()
        elif PENDING_PATH.exists():
            PENDING_PATH.unlink()
    except OSError:
        pass


def cancel_pending() -> bool:
    exists = PENDING_PATH.exists() or PENDING_PATH.is_symlink()
    clear_pending()
    return exists
