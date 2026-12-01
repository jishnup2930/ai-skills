"""Ticket date fields are configured by name and resolved to IDs at run time."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from audit_worklogs import ticket_fields  # noqa: E402

CONFIG = {"ticket_date_fields": {"start": ["Target start"], "end": ["duedate", "Target end"]}}
RESPONSE = {"issues": {"nodes": [{"key": "PROJ-1", "fields": {"customFields": {
    "Target start": {"id": "customfield_1", "value": "2026-11-25"},
    "Target end": {"id": "customfield_2", "value": None},
    "Story Points": {"id": "customfield_3", "value": 3}}}}]}}


class TicketFieldTests(unittest.TestCase):
    def test_names_resolve_to_site_ids(self):
        out = ticket_fields(CONFIG, RESPONSE)
        self.assertEqual(out["ticketFields"], ["summary", "customfield_1", "duedate", "customfield_2"])
        self.assertEqual(out["start"], [{"name": "Target start", "id": "customfield_1"}])
        self.assertEqual(out["notFound"], [])

    def test_execute_read_shape_is_accepted(self):
        slim = {"data": {"issues": RESPONSE["issues"]["nodes"]}}
        self.assertEqual(ticket_fields(CONFIG, slim), ticket_fields(CONFIG, RESPONSE))

    def test_unknown_names_are_skipped(self):
        for response in [None, {}, "junk", {"issues": {"nodes": [{"fields": None}]}}]:
            out = ticket_fields(CONFIG, response)
            self.assertEqual(out["ticketFields"], ["summary", "duedate"])
            self.assertEqual(out["notFound"], ["Target start", "Target end"])


if __name__ == "__main__":
    unittest.main()
