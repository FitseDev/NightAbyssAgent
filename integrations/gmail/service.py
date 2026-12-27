"""Application service boundary for real, read-only Gmail."""
from .errors import GmailError
from .provider import GoogleGmailProvider

MAX_RESULTS = 25
DEFAULT_RESULTS = 8


class GmailService:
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

    def check_unread(self, limit=DEFAULT_RESULTS):
        return self.provider.check_unread(self._limit(limit))

    def list_recent(self, limit=DEFAULT_RESULTS):
        return self.provider.list_recent(self._limit(limit))

    def search(self, query: str, limit=DEFAULT_RESULTS):
        if not isinstance(query, str) or not query.strip():
            return []
        return self.provider.search(query.strip()[:200], self._limit(limit))

    def get_email(self, message_id: str):
        from .errors import GmailNotFoundError
        safe_id = str(message_id or "")
        if not safe_id or len(safe_id) > 200 or any(ord(c) < 32 for c in safe_id):
            raise GmailNotFoundError("Invalid Gmail message ID.")
        return self.provider.get_email(safe_id)


def create_service() -> GmailService:
    """Always return Google Gmail; never fall back to sample data."""
    try:
        return GmailService(GoogleGmailProvider())
    except GmailError:
        raise
    except Exception as exc:
        raise GmailError("Unable to initialize the real Gmail connection.") from exc
