"""Slack activity as evidence on missing and below-target days."""

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from fakes import WEEK, config, raw_input, raw_log
from audit_worklogs import render_report, run_audit

IST = ZoneInfo("Asia/Kolkata")
SEVEN_H = 25200


def ts(stamp: str) -> str:
    return str(datetime.fromisoformat(stamp).replace(tzinfo=IST).timestamp())


def slack_input(messages):
    logs = [raw_log(str(i), f"2026-10-{d}T09:00", SEVEN_H) for i, d in
            enumerate(["26", "27", "29", "30"])]  # Wednesday 28th missing
    data = raw_input({"PROJ-1": logs})
    data["slack"] = {"messages": messages}
    return data


def missing(result):
    return next(f for f in result.findings if f.kind == "MISSING_DAY")


class SlackEvidenceTests(unittest.TestCase):
    def test_activity_is_added_to_missing_day(self):
        data = slack_input([
            {"ts": ts("2026-10-28T10:05"), "channel": "proj", "issue_keys": ["PROJ-7"]},
            {"ts": ts("2026-10-28T16:40"), "channel": "proj", "issue_keys": ["bad key"]},
        ])
        result = run_audit(data, config(), *WEEK)
        ev = [e for e in missing(result).evidence if e.startswith("Slack:")]
        self.assertEqual(len(ev), 1)
        self.assertIn("2 messages, 10:05–16:40", ev[0])
        self.assertIn("PROJ-7", ev[0])
        self.assertNotIn("bad key", ev[0])
        self.assertTrue(any("10:05" in line for line in render_report(result).splitlines()
                            if "no worklog" in line.lower()))

    def test_no_activity_is_stated(self):
        result = run_audit(slack_input([]), config(), *WEEK)
        self.assertIn("Slack: no activity", missing(result).evidence)

    def test_disabled_by_config_or_absent(self):
        data = slack_input([{"ts": ts("2026-10-28T10:05"), "channel": "x"}])
        for result in (run_audit(data, config(slack_evidence=False), *WEEK),
                       run_audit(raw_input({}), config(), *WEEK)):
            self.assertFalse([e for f in result.findings for e in f.evidence
                              if e.startswith("Slack:")])

    def test_bad_timestamp_is_a_warning_not_a_crash(self):
        result = run_audit(slack_input([{"ts": "nope"}]), config(), *WEEK)
        self.assertTrue(any("Slack" in w for w in result.warnings))


if __name__ == "__main__":
    unittest.main()
