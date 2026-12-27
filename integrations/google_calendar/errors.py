"""Stable, non-secret-leaking errors for Google Calendar."""

class CalendarError(RuntimeError):
    """Base exception for the calendar integration."""


class CalendarNotConfiguredError(CalendarError):
    """OAuth credentials or dependencies are unavailable."""


class CalendarProviderError(CalendarError):
    """Google Calendar could not complete the requested read."""


class CalendarNotFoundError(CalendarError):
    """The requested event does not exist or is not accessible."""
