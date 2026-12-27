"""Offline Calendar tests: never contact Google or use the user's credentials."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401  (must come first: isolates HOME)

import json
import tempfile
import time
import unittest
from unittest.mock import patch

from integrations.google_calendar.errors import CalendarError, CalendarNotFoundError
from integrations.google_calendar.models import CalendarEvent
from integrations.google_calendar.service import CalendarService
import integrations.google_calendar.pending as pending


class FixtureProvider:
    mode = "fixture"

    def __init__(self):
        self.events = [
            CalendarEvent("evt-1", "Operating Systems midterm", "Mon, Oct 26, 2026 · 9:00 AM EAT", "Mon, Oct 26, 2026 · 11:00 AM EAT", location="Room 12"),
            CalendarEvent("evt-2", "Project meeting", "Tue, Oct 27, 2026 · 2:00 PM EAT", "Tue, Oct 27, 2026 · 3:00 PM EAT"),
        ]
        self.last = None

    def list_upcoming(self, limit, days_ahead):
        self.last = (limit, days_ahead)
        return self.events[:limit]

    def search(self, query, limit):
        self.last = (query, limit)
        return [e for e in self.events if query.lower() in e.summary.lower()][:limit]

    def get_event(self, event_id):
        self.last = event_id
        for event in self.events:
            if event.event_id == event_id:
                return event
        raise CalendarNotFoundError("Not found in fixture.")

    def create_event(self, summary, start, end, location="", description=""):
        self.last = (summary, start, end, location, description)
        event = CalendarEvent("evt-new", summary, start, end, location=location, description=description, html_link="https://calendar.google.com/calendar/event?eid=evt-new")
        self.events.append(event)
        return event

    def update_event(self, event_id, summary=None, start=None, end=None, location=None, description=None):
        self.last = (event_id, summary, start, end, location, description)
        old = self.get_event(event_id)
        updated = CalendarEvent(
            old.event_id, summary if summary is not None else old.summary,
            start if start is not None else old.start, end if end is not None else old.end,
            location=location if location is not None else old.location,
            description=description if description is not None else old.description,
        )
        self.events = [updated if event.event_id == event_id else event for event in self.events]
        return updated


class CalendarServiceTests(unittest.TestCase):
    def setUp(self):
        self.provider = FixtureProvider()
        self.service = CalendarService(self.provider)

    def test_upcoming_limits_and_days_are_clamped(self):
        rows = self.service.list_upcoming(200, 9999)
        self.assertEqual(len(rows), 2)
        self.assertEqual(self.provider.last, (25, 366))

    def test_invalid_limit_defaults(self):
        self.service.list_upcoming("oops", "bad")
        self.assertEqual(self.provider.last, (8, 14))

    def test_search_matches_event_title(self):
        rows = self.service.search("midterm", 8)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].event_id, "evt-1")

    def test_blank_search_does_not_call_provider(self):
        self.assertEqual(self.service.search("  "), [])
        self.assertIsNone(self.provider.last)

    def test_search_query_is_bounded(self):
        self.service.search("x" * 500)
        self.assertEqual(len(self.provider.last[0]), 120)

    def test_event_details(self):
        self.assertEqual(self.service.get_event("evt-2").summary, "Project meeting")

    def test_invalid_event_id_fails(self):
        with self.assertRaises(CalendarNotFoundError):
            self.service.get_event("bad\nid")
        with self.assertRaises(CalendarNotFoundError):
            self.service.get_event("../../etc/passwd")

    def test_event_dict_is_preview_safe(self):
        row = self.service.get_event("evt-1").to_dict()
        for key in ("event_id", "summary", "start", "end", "location", "description", "html_link"):
            self.assertIn(key, row)

    def test_create_event(self):
        row = self.service.create_event("Review session", "2026-10-24T09:00:00+03:00", "2026-10-24T10:00:00+03:00", "Library", "OS review")
        self.assertEqual(row.summary, "Review session")
        self.assertEqual(self.provider.last[3:], ("Library", "OS review"))

    def test_update_event_only_changes_supplied_fields(self):
        row = self.service.update_event("evt-2", summary="Updated project meeting")
        self.assertEqual(row.summary, "Updated project meeting")
        self.assertEqual(row.event_id, "evt-2")

    def test_timezone_required_for_create(self):
        with self.assertRaises(CalendarError):
            self.service.create_event("Review", "2026-10-24T09:00:00", "2026-10-24T10:00:00")

    def test_end_must_follow_start(self):
        with self.assertRaises(CalendarError):
            self.service.create_event("Review", "2026-10-24T10:00:00+03:00", "2026-10-24T09:00:00+03:00")


class PendingWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path_patcher = patch.object(pending, "PENDING_PATH", Path(self.temp.name) / "pending-write.json")
        self.path_patcher.start()

    def tearDown(self):
        self.path_patcher.stop()
        self.temp.cleanup()

    def test_yes_confirmation_is_accepted_without_code(self):
        expiry = pending.prepare("create", {"summary": "Test"})
        saved_text = pending.PENDING_PATH.read_text()
        saved = json.loads(saved_text)
        self.assertGreater(expiry, time.time())
        self.assertNotIn("code_hash", saved)
        self.assertEqual(pending.get_for_confirmation("yes")['payload']['summary'], "Test")
        pending.clear_pending()
        self.assertFalse(pending.PENDING_PATH.exists())

    def test_no_is_not_authorization(self):
        pending.prepare("create", {"summary": "Test"})
        self.assertEqual(pending.answer_kind("NO"), "no")
        with self.assertRaisesRegex(ValueError, "YES"):
            pending.get_for_confirmation("no")
        self.assertTrue(pending.PENDING_PATH.exists())

    def test_unclear_answer_is_not_authorization(self):
        pending.prepare("create", {"summary": "Test"})
        self.assertEqual(pending.answer_kind("maybe"), "unclear")
        with self.assertRaisesRegex(ValueError, "YES"):
            pending.get_for_confirmation("maybe")

    def test_tool_cannot_invent_yes_when_user_did_not_say_yes(self):
        with self.assertRaisesRegex(ValueError, "reply YES"):
            pending.match_answer("Create this event tomorrow", "yes")

    def test_yes_and_no_must_match_actual_latest_user_message(self):
        self.assertEqual(pending.match_answer("YES", "yes"), "yes")
        self.assertEqual(pending.match_answer("no", "NO"), "no")
        with self.assertRaises(ValueError):
            pending.match_answer("no", "yes")

    def test_expired_pending_write_is_cleared(self):
        pending.prepare("create", {"summary": "Test"})
        saved = json.loads(pending.PENDING_PATH.read_text())
        saved["expires_at"] = time.time() - 1
        pending.PENDING_PATH.write_text(json.dumps(saved))
        with self.assertRaisesRegex(ValueError, "expired"):
            pending.get_for_confirmation("yes")
        self.assertFalse(pending.PENDING_PATH.exists())


if __name__ == "__main__":
    unittest.main()
