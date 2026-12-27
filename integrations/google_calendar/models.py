"""Small, presentation-safe Google Calendar event model."""
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class CalendarEvent:
    event_id: str
    summary: str
    start: str
    end: str
    all_day: bool = False
    location: str = ""
    description: str = ""
    status: str = "confirmed"
    html_link: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
