"""Individual and daily duration checks against the 7-hour target."""

import unittest

from fakes import WEEK, config, raw_input, raw_log
from audit_worklogs import run_audit
from worklog_core import parse_duration, seconds_to_jira

SEVEN_H = 25200


def kinds(result, kind):
    return [f for f in result.findings if f.kind == kind]


class DurationTests(unittest.TestCase):
    def test_exactly_seven_hours_is_not_flagged(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H, created="2026-10-26T16:00")
        result = run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK)
        self.assertEqual(kinds(result, "ENTRY_ABOVE_LIMIT"), [])
        self.assertEqual(kinds(result, "ABOVE_TARGET"), [])
        self.assertEqual(result.days[0].status, "MET")

    def test_individual_entry_above_seven_hours(self):
        log = raw_log("1", "2026-10-26T09:00", 8 * 3600, created="2026-10-26T17:00")
        result = run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK)
        found = kinds(result, "ENTRY_ABOVE_LIMIT")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].worklog_ids, ["1"])
        self.assertIn("8.00h", found[0].message)

    def test_one_second_over_is_flagged(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H + 1, created="2026-10-26T16:00")
        result = run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK)
        self.assertEqual(len(kinds(result, "ENTRY_ABOVE_LIMIT")), 1)

    def test_daily_total_above_seven_hours(self):
        logs = {"PROJ-1": [raw_log("1", "2026-10-29T09:00", 4 * 3600,
                                   created="2026-10-29T13:00")],
                "PROJ-2": [raw_log("2", "2026-10-29T13:30", 4 * 3600,
                                   created="2026-10-29T17:30")]}
        result = run_audit(raw_input(logs), config(), *WEEK)
        above = kinds(result, "ABOVE_TARGET")
        self.assertEqual(len(above), 1)
        self.assertIn("8.00h", above[0].message)
        self.assertEqual(kinds(result, "ENTRY_ABOVE_LIMIT"), [])

    def test_daily_total_exactly_seven_hours_meets_target(self):
        logs = {"PROJ-1": [raw_log("1", "2026-10-29T09:00", 3 * 3600,
                                   created="2026-10-29T12:00"),
                           raw_log("2", "2026-10-29T13:00", 4 * 3600,
                                   created="2026-10-29T17:00", comment="Review")]}
        result = run_audit(raw_input(logs), config(), *WEEK)
        self.assertEqual(result.days[3].status, "MET")

    def test_target_is_configurable(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H, created="2026-10-26T16:00")
        cfg = config(individual_limit_seconds=6 * 3600, daily_target_seconds=6 * 3600)
        result = run_audit(raw_input({"PROJ-1": [log]}), cfg, *WEEK)
        self.assertEqual(len(kinds(result, "ENTRY_ABOVE_LIMIT")), 1)
        self.assertEqual(result.days[0].status, "ABOVE TARGET")

    def test_duration_format_round_trip(self):
        self.assertEqual(seconds_to_jira(25200), "7h")
        self.assertEqual(seconds_to_jira(9000), "2h 30m")
        self.assertEqual(parse_duration("2h 30m"), 9000)
        with self.assertRaises(ValueError):
            seconds_to_jira(90)


if __name__ == "__main__":
    unittest.main()
