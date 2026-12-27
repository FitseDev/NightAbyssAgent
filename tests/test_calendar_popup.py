"""Offline tests for the Calendar write confirmation popup path."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401  (must come first: isolates HOME)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import nightabyss_core as core  # noqa: E402
from integrations.google_calendar import tools  # noqa: E402
from integrations.google_calendar.models import CalendarEvent  # noqa: E402


class CalendarPopupApprovalTests(unittest.TestCase):
    def setUp(self):
        self.old_writes = core.STATE.get("writes", False)
        core.STATE["writes"] = True
        # Keep these tests isolated from the user's database and action-history store.
        self.announce_patcher = patch.object(core, "announce_work", return_value=None)
        self.record_patcher = patch.object(core, "_record", return_value=None)
        self.announce_patcher.start()
        self.record_patcher.start()
        self.event = CalendarEvent(
            event_id="evt-123", summary="Study session",
            start="2026-10-24T09:00:00+03:00", end="2026-10-24T09:15:00+03:00",
        )
        self.service = Mock()
        self.service.create_event.return_value = self.event
        self.service.update_event.return_value = self.event
        self.service.get_event.return_value = self.event

    def tearDown(self):
        self.announce_patcher.stop()
        self.record_patcher.stop()
        core.STATE["writes"] = self.old_writes

    def test_create_yes_opens_popup_and_then_saves(self):
        with patch.object(core, "_confirm", return_value=True) as confirm, \
             patch.object(tools, "create_service", return_value=self.service):
            result = tools.calendar_create_event(
                "Study session", "2026-10-24T09:00:00+03:00", "2026-10-24T09:15:00+03:00"
            )
        self.assertEqual(confirm.call_count, 1, "Calendar should show one purpose-built popup, not a second generic write prompt")
        prompt = confirm.call_args.args[0]
        self.assertTrue(prompt.startswith("__NIGHTABYSS_CALENDAR_CONFIRM__"))
        self.assertIn("Study session", prompt)
        self.assertIn("2026-10-24T09:00:00+03:00", prompt)
        self.service.create_event.assert_called_once()
        self.assertIn("created successfully", result)

    def test_create_no_does_not_save(self):
        with patch.object(core, "_confirm", return_value=False), \
             patch.object(tools, "create_service", return_value=self.service):
            result = tools.calendar_create_event(
                "Study session", "2026-10-24T09:00:00+03:00", "2026-10-24T09:15:00+03:00"
            )
        self.service.create_event.assert_not_called()
        self.assertIn("declined", result.lower())

    def test_writes_off_blocks_before_confirmation(self):
        core.STATE["writes"] = False
        with patch.object(core, "_confirm") as confirm, patch.object(tools, "create_service") as service:
            result = tools.calendar_create_event(
                "Study session", "2026-10-24T09:00:00+03:00", "2026-10-24T09:15:00+03:00"
            )
        confirm.assert_not_called()
        service.assert_not_called()
        self.assertIn("writes are disabled", result.lower())

    def test_update_yes_opens_popup_then_updates(self):
        with patch.object(core, "_confirm", return_value=True) as confirm, \
             patch.object(tools, "create_service", return_value=self.service):
            result = tools.calendar_update_event("evt-123", summary="Exam preparation")
        self.assertEqual(confirm.call_count, 1, "Calendar update should show one purpose-built popup")
        prompt = confirm.call_args.args[0]
        self.assertTrue(prompt.startswith("__NIGHTABYSS_CALENDAR_CONFIRM__"))
        self.assertIn("Exam preparation", prompt)
        self.service.update_event.assert_called_once()
        self.assertIn("updated successfully", result)

    def test_update_no_does_not_change_event(self):
        with patch.object(core, "_confirm", return_value=False), \
             patch.object(tools, "create_service", return_value=self.service):
            result = tools.calendar_update_event("evt-123", summary="Exam preparation")
        self.service.update_event.assert_not_called()
        self.assertIn("declined", result.lower())


if __name__ == "__main__":
    unittest.main()
