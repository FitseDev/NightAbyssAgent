"""Google Gmail read-only API provider."""
import base64
import re
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Protocol

from .auth import get_credentials
from .errors import GmailNotFoundError, GmailProviderError
from .models import EmailDetail, EmailSummary


class GmailProvider(Protocol):
    mode: str
    def check_unread(self, limit: int) -> list[EmailSummary]: ...
    def list_recent(self, limit: int) -> list[EmailSummary]: ...
    def search(self, query: str, limit: int) -> list[EmailSummary]: ...
    def get_email(self, message_id: str) -> EmailDetail: ...


def _decode_header(value: str | None) -> str:
    if not value:
        return "(no subject)"
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeError, ValueError):
        return value


class _HTMLToText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript"}:
            self.skip_depth += 1
        elif not self.skip_depth and tag.lower() in {"br", "p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript"} and self.skip_depth:
            self.skip_depth -= 1
        elif not self.skip_depth and tag.lower() in {"p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def html_to_text(value: str) -> str:
    parser = _HTMLToText()
    try:
        parser.feed(value)
        parser.close()
        text = "".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]*>", " ", value)
    text = text.replace("\r", "")
    text = re.sub(r"[\t\f\v ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class GoogleGmailProvider:
    """Google Gmail API adapter restricted to Gmail's read-only OAuth scope."""
    mode = "google"

    def __init__(self):
        self._api = None

    def _client(self):
        if self._api is None:
            try:
                from googleapiclient.discovery import build
            except ImportError as exc:
                raise GmailProviderError("Google Gmail dependencies are missing. Install requirements-gmail.txt.") from exc
            try:
                self._api = build("gmail", "v1", credentials=get_credentials(), cache_discovery=False)
            except Exception as exc:
                # Error text can include sensitive request details; expose a stable message instead.
                from .errors import GmailNotConfiguredError
                if isinstance(exc, GmailNotConfiguredError):
                    raise
                raise GmailProviderError("Could not initialize Gmail. Check OAuth setup and network access.") from exc
        return self._api

    @staticmethod
    def _header(headers: list[dict], key: str) -> str:
        for item in headers or []:
            if item.get("name", "").lower() == key.lower():
                return _decode_header(item.get("value"))
        return ""

    @staticmethod
    def _decode_part(data: str, charset: str = "utf-8") -> str:
        if not data:
            return ""
        try:
            raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
            return raw.decode(charset or "utf-8", errors="replace")
        except (ValueError, UnicodeError):
            return ""

    def _body(self, payload: dict) -> str:
        plain, html = [], []
        def visit(part):
            mime = (part.get("mimeType") or "").lower()
            filename = part.get("filename") or ""
            body_obj = part.get("body") or {}
            data = body_obj.get("data")
            if not filename and data and mime in ("text/plain", "text/html"):
                decoded = self._decode_part(data)
                if mime == "text/plain": plain.append(decoded)
                else: html.append(decoded)
            for child in part.get("parts") or []:
                visit(child)
        visit(payload or {})
        body = "\n\n".join(plain).strip()
        if not body and html:
            body = html_to_text("\n".join(html))
        return body[:30000]

    def _summary_from_raw(self, raw: dict, message_id: str) -> EmailSummary:
        payload = raw.get("payload") or {}
        headers = payload.get("headers") or []
        labels = tuple(str(x) for x in raw.get("labelIds") or [])
        date_header = self._header(headers, "Date") or str(raw.get("internalDate", ""))
        if date_header.isdigit():
            try:
                date_header = datetime.fromtimestamp(int(date_header) / 1000, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")
            except (ValueError, OSError, OverflowError):
                date_header = ""
        else:
            try:
                parsed = parsedate_to_datetime(date_header)
                date_header = parsed.astimezone().strftime("%Y-%m-%d %H:%M %Z") if parsed else date_header
            except (TypeError, ValueError, OverflowError):
                pass
        return EmailSummary(
            message_id=str(raw.get("id", message_id)),
            thread_id=str(raw.get("threadId", "")),
            sender=self._header(headers, "From") or "Unknown sender",
            recipient=self._header(headers, "To"),
            subject=self._header(headers, "Subject") or "(no subject)",
            date=date_header or "Unknown date",
            snippet=html_to_text(str(raw.get("snippet", "")))[:600],
            unread="UNREAD" in labels,
            labels=labels,
        )

    def _fetch_summary(self, message_id: str) -> EmailSummary:
        try:
            raw = self._client().users().messages().get(
                userId="me", id=message_id, format="metadata",
                metadataHeaders=["From", "To", "Subject", "Date"],
            ).execute()
        except Exception as exc:
            raise GmailProviderError("Could not retrieve Gmail message metadata.") from exc
        return self._summary_from_raw(raw, message_id)

    def _fetch_detail(self, message_id: str) -> EmailDetail:
        try:
            raw = self._client().users().messages().get(userId="me", id=message_id, format="full").execute()
        except Exception as exc:
            # Don't bubble raw API diagnostics into the conversation/logs.
            raise GmailProviderError("Could not retrieve that Gmail message. Check connection and message access.") from exc
        payload = raw.get("payload") or {}
        summary = self._summary_from_raw(raw, message_id)
        return EmailDetail(summary, self._body(payload))

    def _list(self, query: str, limit: int) -> list[EmailSummary]:
        try:
            params = {"userId": "me", "maxResults": limit}
            if query:
                params["q"] = query
            payload = self._client().users().messages().list(**params).execute()
            messages = payload.get("messages") or []
            return [self._fetch_summary(str(m["id"])) for m in messages if m.get("id")]
        except GmailProviderError:
            raise
        except Exception as exc:
            raise GmailProviderError("Could not list Gmail messages. Check OAuth access and network connection.") from exc

    def check_unread(self, limit: int) -> list[EmailSummary]:
        return self._list("is:unread", limit)

    def list_recent(self, limit: int) -> list[EmailSummary]:
        return self._list("", limit)

    def search(self, query: str, limit: int) -> list[EmailSummary]:
        if not query.strip():
            return []
        return self._list(query.strip()[:200], limit)

    def get_email(self, message_id: str) -> EmailDetail:
        if not message_id or len(message_id) > 200 or any(ord(c) < 32 for c in message_id):
            raise GmailNotFoundError("Invalid Gmail message ID.")
        return self._fetch_detail(message_id)
