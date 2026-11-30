"""Missing weekdays, exclusions, pagination and retrieval failures."""

import unittest

from fakes import WEEK, FakeJira, config, raw_input, raw_log
from audit_worklogs import default_date_range, run_audit
from worklog_core import RetrievalError, fetch_all_pages
from datetime import date

SEVEN_H = 25200


def full_day(wid: str, day: str) -> dict:
    return raw_log(wid, f"{day}T09:00", SEVEN_H, created=f"{day}T16:00")


class MissingWeekdayTests(unittest.TestCase):
    def test_missing_weekday_is_reported(self):
        logs = [full_day(str(i), f"2026-10-{d}") for i, d in
                enumerate(["26", "27", "29", "30"])]  # Wednesday 28th missing
        result = run_audit(raw_input({"PROJ-1": logs}), config(), *WEEK)
        missing = [f for f in result.findings if f.kind == "MISSING_DAY"]
        self.assertEqual([f.work_date for f in missing], [date(2026, 10, 28)])
        statuses = {s.day.isoformat(): s.status for s in result.days}
        self.assertEqual(statuses["2026-10-28"], "MISSING")
        self.assertEqual(statuses["2026-10-26"], "MET")
        self.assertIn("2026-10-28", "\n".join(
            line for line in result_report(result) if "no worklog" in line.lower()))

    def test_holiday_and_leave_are_not_missing(self):
        logs = [full_day("1", "2026-10-26"), full_day("2", "2026-10-27")]
        cfg = config(holidays=["2026-10-28"], leave_days=["2026-10-29", "2026-10-30"])
        result = run_audit(raw_input({"PROJ-1": logs}), cfg, *WEEK)
        self.assertFalse([f for f in result.findings if f.kind == "MISSING_DAY"])
        statuses = [s.status for s in result.days]
        self.assertEqual(statuses, ["MET", "MET", "HOLIDAY", "LEAVE", "LEAVE"])

    def test_below_target_day(self):
        logs = [raw_log("1", "2026-10-26T09:00", 3600)]
        result = run_audit(raw_input({"PROJ-1": logs}), config(), *WEEK)
        self.assertEqual(result.days[0].status, "BELOW TARGET")

    def test_grouping_uses_started_not_created(self):
        log = raw_log("1", "2026-10-26T09:00", SEVEN_H, created="2026-10-27T10:00")
        result = run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK)
        self.assertEqual(result.days[0].total_seconds, SEVEN_H)
        self.assertEqual(result.days[1].status, "MISSING")

    def test_other_employees_worklogs_are_never_reported(self):
        other = raw_log("9", "2026-10-26T09:00", SEVEN_H,
                        author={"accountId": "user-2", "displayName": "Someone Else"})
        result = run_audit(raw_input({"PROJ-1": [other]}), config(), *WEEK)
        self.assertEqual(result.worklogs, [])
        self.assertEqual(result.other_authors_dropped, 1)
        self.assertNotIn("Someone Else", "".join(result_report(result)))

    def test_default_range_is_previous_week(self):
        self.assertEqual(default_date_range(date(2026, 11, 3)), WEEK)
        self.assertEqual(default_date_range(date(2026, 11, 2)), WEEK)  # Monday


class RetrievalTests(unittest.TestCase):
    def test_multiple_pages_are_all_fetched(self):
        logs = [full_day(str(i), "2026-10-26") for i in range(5)]
        jira = FakeJira({"PROJ-1": logs}, page_size=2)
        pages = fetch_all_pages(jira, "PROJ-1", page_size=2)
        self.assertEqual(len(pages), 3)
        self.assertEqual(sum(len(p["worklogs"]) for p in pages), 5)
        self.assertEqual([c[1] for c in jira.read_calls], [0, 2, 4])

    def test_api_failure_raises_retrieval_error(self):
        with self.assertRaises(RetrievalError):
            fetch_all_pages(FakeJira({}, fail_reads=True), "PROJ-1")

    def test_incomplete_pages_are_reported_not_hidden(self):
        data = raw_input({"PROJ-1": [full_day("1", "2026-10-26")]},
                         errors=["PROJ-2: worklog fetch failed: 503"])
        data["issues"][0]["pages"][0]["total"] = 3
        result = run_audit(data, config(), *WEEK)
        self.assertEqual(len(result.warnings), 2)
        self.assertIn("Incomplete data", "".join(result_report(result)))

    def test_missing_user_identity_is_an_error(self):
        data = raw_input({})
        data["user"] = {}
        with self.assertRaises(RetrievalError):
            run_audit(data, config(), *WEEK)

    def test_is_last_is_honoured_when_total_is_absent(self):
        class NoTotal(FakeJira):
            def list_worklogs(self, issue_key, start_at, max_results):
                page = super().list_worklogs(issue_key, start_at, max_results)
                page["isLast"] = start_at + len(page["worklogs"]) >= len(self.logs[issue_key])
                del page["total"]
                return page
        logs = [full_day(str(i), "2026-10-26") for i in range(5)]
        pages = fetch_all_pages(NoTotal({"PROJ-1": logs}, page_size=2), "PROJ-1")
        self.assertEqual(sum(len(p["worklogs"]) for p in pages), 5)

    def test_repeated_pages_are_counted_once_with_warning(self):
        data = raw_input({"PROJ-1": [raw_log("1", "2026-10-26T09:00", 4 * 3600)]})
        data["issues"][0]["pages"].append(data["issues"][0]["pages"][0])
        result = run_audit(data, config(), *WEEK)
        self.assertEqual(result.days[0].total_seconds, 4 * 3600)
        self.assertTrue(any("more than once" in w for w in result.warnings))
        self.assertFalse([f for f in result.findings if f.kind == "DUPLICATE"])

    def test_report_escapes_table_breaking_text(self):
        log = raw_log("1", "2026-10-26T09:00", 8 * 3600, comment="a\\|b\r\n| c")
        report = result_report(run_audit(raw_input({"PROJ-1": [log]}), config(), *WEEK))
        row = next(line for line in report if "| 2026-10-26 | PROJ-1 | Individual" in line)
        self.assertEqual(row.count(" | "), 4)  # still exactly five columns


def result_report(result):
    from audit_worklogs import render_report
    return render_report(result).splitlines()


if __name__ == "__main__":
    unittest.main()
