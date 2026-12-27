"""Google Calendar API adapter for reading and confirmed event create/update."""
from datetime import datetime, timedelta, timezone
from typing import Any

from .auth import get_credentials
from .errors import CalendarError, CalendarNotConfiguredError, CalendarNotFoundError, CalendarProviderError
from .models import CalendarEvent

_FIELDS = "items(id,summary,description,location,start,end,status,htmlLink)"
_EVENT_FIELDS = "id,summary,description,location,start,end,status,htmlLink"


def _when(value: dict[str, Any] | None) -> tuple[str, bool]:
    value = value or {}
    if value.get("dateTime"):
        raw = str(value["dateTime"])
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            dt = dt.astimezone()
            return dt.strftime("%a, %b %-d, %Y · %-I:%M %p %Z"), False
        except (ValueError, OverflowError):
            return raw, False
    date = str(value.get("date") or "Unknown date")
    return f"All day · {date}", True


def _api_event_time(value: str) -> dict[str, str]:
    """Require a timezone-qualified ISO date-time to prevent ambiguous writes."""
    if not isinstance(value, str) or not value.strip():
        raise CalendarError("Provide a date and time with a timezone offset, such as 2026-10-24T09:00:00+03:00.")
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise CalendarError("Invalid date/time. Use ISO format with a timezone offset, e.g. 2026-10-24T09:00:00+03:00.") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise CalendarError("Date/time must include its timezone offset, e.g. +03:00 for Addis Ababa.")
    result = {"dateTime": dt.isoformat()}
    zone_key = getattr(dt.tzinfo, "key", None)
    if zone_key:
        result["timeZone"] = zone_key
    return result


def _clean_optional(value: str | None, name: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CalendarError(f"{name} must be text.")
    value = value.strip()
    if len(value) > limit:
        raise CalendarError(f"{name} is too long (maximum {limit} characters).")
    if any(ord(ch) == 0 for ch in value):
        raise CalendarError(f"{name} contains an invalid character.")
    return value


class GoogleCalendarProvider:
    """Lazy-loaded API client; writable actions only create/update events on primary."""
    mode = "google"

    def __init__(self):
        self._api = None

    def _client(self):
        if self._api is None:
            try:
                from googleapiclient.discovery import build
            except ImportError as exc:
                raise CalendarNotConfiguredError(
                    "Google Calendar dependencies are missing. Install requirements-calendar.txt."
                ) from exc
            try:
                self._api = build("calendar", "v3", credentials=get_credentials(), cache_discovery=False)
            except CalendarError:
                raise
            except Exception as exc:
                raise CalendarProviderError(
                    "Could not initialize Google Calendar. Check OAuth setup and network access."
                ) from exc
        return self._api

    @staticmethod
    def _normalize(raw: dict[str, Any]) -> CalendarEvent:
        start, all_day = _when(raw.get("start"))
        end, end_all_day = _when(raw.get("end"))
        return CalendarEvent(
            event_id=str(raw.get("id") or ""),
            summary=str(raw.get("summary") or "(untitled event)")[:500],
            start=start,
            end=end,
            all_day=all_day or end_all_day,
            location=str(raw.get("location") or "").strip()[:500],
            description=str(raw.get("description") or "").strip()[:8000],
            status=str(raw.get("status") or "confirmed"),
            html_link=str(raw.get("htmlLink") or ""),
        )

    @staticmethod
    def _safe_event_id(event_id: str) -> str:
        value = str(event_id or "").strip()
        if not value or len(value) > 1024 or any(ord(c) < 32 for c in value) or any(c in value for c in "/\\?#"):
            raise CalendarNotFoundError("Invalid Google Calendar event ID.")
        return value

    def list_upcoming(self, limit: int, days_ahead: int = 14) -> list[CalendarEvent]:
        now = datetime.now(timezone.utc)
        try:
            result = self._client().events().list(
                calendarId="primary", timeMin=now.isoformat(),
                timeMax=(now + timedelta(days=days_ahead)).isoformat(),
                maxResults=limit, singleEvents=True, orderBy="startTime", fields=_FIELDS,
            ).execute()
        except CalendarError:
            raise
        except Exception as exc:
            raise CalendarProviderError("Could not read upcoming Google Calendar events. Check the connection and Calendar API access.") from exc
        return [self._normalize(row) for row in (result.get("items") or []) if row.get("status") != "cancelled"]

    def search(self, query: str, limit: int) -> list[CalendarEvent]:
        now = datetime.now(timezone.utc)
        try:
            result = self._client().events().list(
                calendarId="primary", q=query,
                timeMin=(now - timedelta(days=365)).isoformat(),
                timeMax=(now + timedelta(days=365)).isoformat(),
                maxResults=limit, singleEvents=True, orderBy="startTime", fields=_FIELDS,
            ).execute()
        except CalendarError:
            raise
        except Exception as exc:
            raise CalendarProviderError("Could not search Google Calendar. Check the connection and Calendar API access.") from exc
        return [self._normalize(row) for row in (result.get("items") or []) if row.get("status") != "cancelled"]

    def get_event(self, event_id: str) -> CalendarEvent:
        safe_id = self._safe_event_id(event_id)
        try:
            result = self._client().events().get(calendarId="primary", eventId=safe_id, fields=_EVENT_FIELDS).execute()
        except CalendarError:
            raise
        except Exception as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            if status == 404:
                raise CalendarNotFoundError("No accessible event with that ID was found in the primary calendar.") from exc
            raise CalendarProviderError("Could not open that Google Calendar event. Check its ID and calendar access.") from exc
        return self._normalize(result)

    def create_event(self, summary: str, start: str, end: str, location: str = "", description: str = "") -> CalendarEvent:
        title = _clean_optional(summary, "Event title", 500)
        if not title:
            raise CalendarError("An event title is required.")
        start_obj, end_obj = _api_event_time(start), _api_event_time(end)
        start_dt = datetime.fromisoformat(start_obj["dateTime"])
        end_dt = datetime.fromisoformat(end_obj["dateTime"])
        if end_dt <= start_dt:
            raise CalendarError("The event end time must be later than its start time.")
        body = {
            "summary": title,
            "start": start_obj,
            "end": end_obj,
        }
        loc = _clean_optional(location, "Location", 500)
        desc = _clean_optional(description, "Description", 8000)
        if loc:
            body["location"] = loc
        if desc:
            body["description"] = desc
        try:
            result = self._client().events().insert(
                calendarId="primary", body=body, sendUpdates="none",
            ).execute()
        except CalendarError:
            raise
        except Exception as exc:
            raise CalendarProviderError("Google Calendar could not create the event. Check OAuth write access.") from exc
        return self._normalize(result)

    def update_event(
        self, event_id: str, summary: str | None = None, start: str | None = None,
        end: str | None = None, location: str | None = None, description: str | None = None,
    ) -> CalendarEvent:
        safe_id = self._safe_event_id(event_id)
        body: dict[str, Any] = {}
        if summary is not None:
            title = _clean_optional(summary, "Event title", 500)
            if not title:
                raise CalendarError("Event title cannot be blank. Use the existing title or provide a new one.")
            body["summary"] = title
        if (start is None) != (end is None):
            raise CalendarError("When changing event time, provide both the new start and end time.")
        if start is not None and end is not None:
            start_obj, end_obj = _api_event_time(start), _api_event_time(end)
            if datetime.fromisoformat(end_obj["dateTime"]) <= datetime.fromisoformat(start_obj["dateTime"]):
                raise CalendarError("The event end time must be later than its start time.")
            body["start"], body["end"] = start_obj, end_obj
        if location is not None:
            body["location"] = _clean_optional(location, "Location", 500) or ""
        if description is not None:
            body["description"] = _clean_optional(description, "Description", 8000) or ""
        if not body:
            raise CalendarError("Provide at least one change to make to the event.")
        try:
            result = self._client().events().patch(
                calendarId="primary", eventId=safe_id, body=body, sendUpdates="none",
            ).execute()
        except CalendarError:
            raise
        except Exception as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            if status == 404:
                raise CalendarNotFoundError("No accessible event with that ID was found in the primary calendar.") from exc
            raise CalendarProviderError("Google Calendar could not update the event. Check OAuth write access.") from exc
        return self._normalize(result)
