"""Application service boundary for Google Calendar read and confirmed writes."""
from .errors import CalendarNotFoundError, CalendarError
from .provider import GoogleCalendarProvider
from datetime import datetime

MAX_RESULTS = 25
DEFAULT_RESULTS = 8
MAX_DAYS_AHEAD = 366


class CalendarService:
    def __init__(self, provider):
        self.provider = provider
        self.mode = provider.mode

    @staticmethod
    def _limit(value: int | str | None) -> int:
        try:
            n = int(value) if value is not None else DEFAULT_RESULTS
        except (TypeError, ValueError):
            n = DEFAULT_RESULTS
        return max(1, min(n, MAX_RESULTS))

    @staticmethod
    def _days(value: int | str | None) -> int:
        try:
            n = int(value) if value is not None else 14
        except (TypeError, ValueError):
            n = 14
        return max(1, min(n, MAX_DAYS_AHEAD))

    def list_upcoming(self, limit=DEFAULT_RESULTS, days_ahead=14):
        return self.provider.list_upcoming(self._limit(limit), self._days(days_ahead))

    def search(self, query: str, limit=DEFAULT_RESULTS):
        if not isinstance(query, str) or not query.strip():
            return []
        clean = query.strip()[:120]
        if any(ord(char) < 32 for char in clean):
            return []
        return self.provider.search(clean, self._limit(limit))

    @staticmethod
    def _event_id(event_id: str) -> str:
        safe_id = str(event_id or "").strip()
        if not safe_id or len(safe_id) > 1024 or any(ord(c) < 32 for c in safe_id) or any(c in safe_id for c in "/\\?#"):
            raise CalendarNotFoundError("Invalid Google Calendar event ID.")
        return safe_id

    def get_event(self, event_id: str):
        return self.provider.get_event(self._event_id(event_id))

    @staticmethod
    def _write_datetime(value, label):
        if not isinstance(value, str) or not value.strip():
            raise CalendarError(f"{label} must be a timezone-qualified ISO date/time.")
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise CalendarError(f"Invalid {label}. Use ISO format such as 2026-10-24T09:00:00+03:00.") from exc
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise CalendarError(f"{label} must include a timezone offset, such as +03:00 for Addis Ababa.")
        return dt

    @staticmethod
    def _write_text(value, label, limit, allow_blank=True):
        if not isinstance(value, str):
            raise CalendarError(f"{label} must be text.")
        clean = value.strip()
        if len(clean) > limit:
            raise CalendarError(f"{label} is too long (maximum {limit} characters).")
        if not allow_blank and not clean:
            raise CalendarError(f"{label} is required.")
        if any(ord(c) == 0 for c in clean):
            raise CalendarError(f"{label} contains an invalid character.")
        return clean

    def create_event(self, summary, start, end, location="", description=""):
        title = self._write_text(summary, "Event title", 500, allow_blank=False)
        s = self._write_datetime(start, "Start time")
        e = self._write_datetime(end, "End time")
        if e <= s:
            raise CalendarError("The event end time must be later than the start time.")
        location = self._write_text(location or "", "Location", 500)
        description = self._write_text(description or "", "Description", 8000)
        return self.provider.create_event(title, s.isoformat(), e.isoformat(), location, description)

    def update_event(self, event_id, summary=None, start=None, end=None, location=None, description=None):
        self._event_id(event_id)
        if (start is None) != (end is None):
            raise CalendarError("When changing event time, provide both the new start and end time.")
        if start is not None:
            s = self._write_datetime(start, "Start time")
            e = self._write_datetime(end, "End time")
            if e <= s:
                raise CalendarError("The event end time must be later than the start time.")
            start, end = s.isoformat(), e.isoformat()
        if summary is not None:
            summary = self._write_text(summary, "Event title", 500, allow_blank=False)
        if location is not None:
            location = self._write_text(location, "Location", 500)
        if description is not None:
            description = self._write_text(description, "Description", 8000)
        if all(value is None for value in (summary, start, end, location, description)):
            raise CalendarError("Provide at least one change to make to the event.")
        return self.provider.update_event(
            self._event_id(event_id), summary=summary, start=start, end=end,
            location=location, description=description,
        )


def create_service() -> CalendarService:
    """Always initialize the real Google Calendar provider; never use sample data."""
    try:
        return CalendarService(GoogleCalendarProvider())
    except CalendarError:
        raise
    except Exception as exc:
        from .errors import CalendarProviderError
        raise CalendarProviderError("Unable to initialize Google Calendar.") from exc
