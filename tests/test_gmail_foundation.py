"""Offline Gmail service tests. Network calls and live credentials are not required."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401  (must come first: isolates HOME)

import os
import unittest
from unittest.mock import patch

from integrations.gmail.errors import GmailNotConfiguredError, GmailNotFoundError
from integrations.gmail.models import EmailDetail, EmailSummary
from integrations.gmail import provider as provider_module
from integrations.gmail.provider import GoogleGmailProvider, html_to_text
from integrations.gmail.service import GmailService, create_service


class FixtureProvider:
    """Small in-test provider; no sample provider ships in runtime code."""
    mode = "fixture"

    def __init__(self):
        self.messages = [
            EmailDetail(EmailSummary("test-001", "thread-001", "University <office@example.test>", "me@example.test", "Operating Systems lab schedule", "2026-10-21 09:00 EAT", "Lab schedule and room assignment.", True, ("INBOX", "UNREAD")), "The lab schedule is ready."),
            EmailDetail(EmailSummary("test-002", "thread-002", "GitHub <notify@example.test>", "me@example.test", "Repository security alert", "2026-10-21 08:00 EAT", "A repository alert.", True, ("INBOX", "UNREAD")), "Review your repository security settings."),
            EmailDetail(EmailSummary("test-003", "thread-003", "Library <library@example.test>", "me@example.test", "Book renewal receipt", "2026-10-20 10:00 EAT", "Renewal receipt.", False, ("INBOX",)), "Your book has been renewed."),
        ]
        self.by_id = {m.summary.message_id: m for m in self.messages}

    def check_unread(self, limit):
        return [m.summary for m in self.messages if m.summary.unread][:limit]

    def list_recent(self, limit):
        return [m.summary for m in self.messages][:limit]

    def search(self, query, limit):
        query = query.lower().strip()
        pool = self.messages
        if "is:unread" in query:
            pool = [m for m in pool if m.summary.unread]
        if "from:" in query:
            wanted = query.split("from:", 1)[1].split()[0]
            pool = [m for m in pool if wanted in m.summary.sender.lower()]
        terms = [t for t in query.split() if ":" not in t]
        pool = [m for m in pool if all(t in (m.summary.subject + " " + m.summary.sender + " " + m.summary.snippet).lower() for t in terms)]
        return [m.summary for m in pool][:limit]

    def get_email(self, message_id):
        try:
            return self.by_id[message_id]
        except KeyError as exc:
            raise GmailNotFoundError("Message not found in test fixture.") from exc


class GmailRealOnlyTests(unittest.TestCase):
    def setUp(self):
        self.provider = FixtureProvider()
        self.service = GmailService(self.provider)

    def test_unread_returns_only_unread(self):
        items = self.service.check_unread(20)
        self.assertEqual(len(items), 2)
        self.assertTrue(all(item.unread for item in items))

    def test_recent_has_normalized_summaries(self):
        items = self.service.list_recent(2)
        self.assertEqual(len(items), 2)
        row = items[0].to_dict()
        for key in ("message_id", "sender", "subject", "date", "snippet", "unread", "labels"):
            self.assertIn(key, row)
        self.assertNotIn("body", row)

    def test_search_by_subject(self):
        items = self.service.search("operating", 8)
        self.assertEqual(len(items), 1)
        self.assertIn("Operating Systems", items[0].subject)

    def test_search_by_sender(self):
        items = self.service.search("from:github", 8)
        self.assertEqual(len(items), 1)
        self.assertIn("GitHub", items[0].sender)

    def test_email_detail(self):
        item = self.service.get_email("test-001")
        self.assertIn("lab schedule", item.body.lower())
        self.assertNotIn("<html", item.body.lower())

    def test_unknown_id_is_clean_error(self):
        with self.assertRaises(GmailNotFoundError):
            self.service.get_email("does-not-exist")

    def test_limit_is_clamped(self):
        self.assertEqual(self.service._limit(0), 1)
        self.assertEqual(self.service._limit("invalid"), 8)
        self.assertLessEqual(len(self.service.list_recent(100000)), 25)

    def test_html_cleanup(self):
        cleaned = html_to_text("<h1>Hi</h1><p>World</p><script>ignore me</script>")
        self.assertIn("Hi", cleaned)
        self.assertIn("World", cleaned)
        self.assertNotIn("ignore me", cleaned)

    def test_factory_is_google_only_even_if_legacy_variable_says_otherwise(self):
        with patch.dict(os.environ, {"NIGHTABYSS_GMAIL_MODE": "mock"}):
            service = create_service()
        self.assertEqual(service.mode, "google")
        self.assertIsInstance(service.provider, GoogleGmailProvider)
        self.assertFalse(hasattr(provider_module, "MockGmailProvider"))

    def test_missing_client_credentials_fails_clearly(self):
        from integrations.gmail.auth import get_credentials
        with patch.dict(os.environ, {"NIGHTABYSS_GMAIL_CREDENTIALS": "/tmp/nightabyss-missing-client-credentials.json"}):
            with self.assertRaises(GmailNotConfiguredError) as ctx:
                get_credentials()
        self.assertIn("OAuth is not configured", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
