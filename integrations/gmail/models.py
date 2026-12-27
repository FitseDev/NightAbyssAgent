"""Small, stable Gmail data models shared by providers, tools, and previews."""
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class EmailSummary:
    message_id: str
    thread_id: str
    sender: str
    recipient: str
    subject: str
    date: str
    snippet: str
    unread: bool
    labels: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["labels"] = list(self.labels)
        return row


@dataclass(frozen=True)
class EmailDetail:
    summary: EmailSummary
    body: str

    def to_dict(self) -> dict[str, Any]:
        return {**self.summary.to_dict(), "body": self.body}
