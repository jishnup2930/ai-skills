"""Automatic/suspicious worklog detection and duplicate detection."""

import unittest

from fakes import WEEK, USER, config, raw_input, raw_log
from audit_worklogs import run_audit
from detectors import HIGH, POSSIBLE

SEVEN_H = 25200
BOT = {"accountId": "bot-42", "displayName": "Timesheet Automation"}


def auto(result):
    return {f.worklog_ids[0]: f for f in result.findings if f.kind == "AUTO_LOG"}


class AutoLogTests(unittest.TestCase):
    def test_automation_account_is_high_confidence(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H, created="2026-10-26T16:00",
                      author=USER, update_author=BOT)
        cfg = config(automation_accounts=["bot-42"])
        finding = auto(run_audit(raw_input({"PROJ-1": [log]}), cfg, *WEEK))["1"]
        self.assertEqual(finding.confidence, HIGH)
        self.assertTrue(any("automation account" in e for e in finding.evidence))

    def test_automation_marker_in_comment_is_high_confidence(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H, created="2026-10-26T16:00",
                      comment="Automatically logged from calendar")
        finding = auto(run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK))["1"]
        self.assertEqual(finding.confidence, HIGH)

    def test_creation_outside_working_hours_is_only_possible(self):
        log = raw_log("1", "2026-10-26T09:00", 3600, created="2026-10-26T19:21")
        finding = auto(run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK))["1"]
        self.assertEqual(finding.confidence, POSSIBLE)
        self.assertTrue(any("19:21" in e for e in finding.evidence))

    def test_late_creation_alone_is_possible_not_high(self):
        log = raw_log("1", "2026-10-26T09:00", 3600, created="2026-10-30T11:00")
        finding = auto(run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK))["1"]
        self.assertEqual(finding.confidence, POSSIBLE)
        self.assertTrue(any("after the work" in e for e in finding.evidence))

    def test_batch_creation_is_possible(self):
        logs = [raw_log(str(i), f"2026-10-2{6 + i}T09:00", SEVEN_H,
                        created="2026-10-30T17:00") for i in range(3)]
        found = auto(run_audit(raw_input({"PROJ-1": logs}), config(), *WEEK))
        self.assertEqual(set(found), {"0", "1", "2"})
        self.assertTrue(all(f.confidence == POSSIBLE for f in found.values()))

    def test_normal_entry_is_not_flagged(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H, created="2026-10-26T16:00")
        self.assertEqual(auto(run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK)), {})


class DuplicateTests(unittest.TestCase):
    def test_potential_duplicate_is_detected(self):
        logs = [raw_log("1", "2026-10-27T10:00", 7200, created="2026-10-27T12:00",
                        comment="Fixed login bug"),
                raw_log("2", "2026-10-27T10:10", 7200, created="2026-10-27T12:10",
                        comment="Fixed login bug.")]
        result = run_audit(raw_input({"PROJ-1": logs}), config(), *WEEK)
        dups = [f for f in result.findings if f.kind == "DUPLICATE"]
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0].worklog_ids, ["1", "2"])
        self.assertEqual(dups[0].message, "Potential duplicate worklogs")

    def test_different_issues_or_far_apart_are_not_duplicates(self):
        logs = {"PROJ-1": [raw_log("1", "2026-10-27T10:00", 7200,
                                   created="2026-10-27T12:00")],
                "PROJ-2": [raw_log("2", "2026-10-27T10:05", 7200,
                                   created="2026-10-27T12:05"),
                           raw_log("3", "2026-10-27T14:00", 7200,
                                   created="2026-10-27T16:00")]}
        result = run_audit(raw_input(logs), config(), *WEEK)
        self.assertFalse([f for f in result.findings if f.kind == "DUPLICATE"])


class OtherValidationTests(unittest.TestCase):
    def test_empty_comment_flagged_and_start_time_ignored(self):
        log = raw_log("1", "2026-10-26T05:00", 3600, created="2026-10-26T10:00",
                      comment="")
        result = run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK)
        found = {f.kind for f in result.findings}
        self.assertIn("EMPTY_COMMENT", found)
        self.assertNotIn("UNUSUAL_START", found)  # start time is not checked


if __name__ == "__main__":
    unittest.main()
