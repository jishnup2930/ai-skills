"""Suggested time + description for missing days, and the local session scan."""

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fakes import USER, WEEK, FakeJira, config, raw_input, raw_log
from audit_worklogs import plan_document, render_report, run_audit
from local_sessions import active_seconds, pick_subjects, scan
from validate_corrections import CorrectionExecutor

IST = ZoneInfo("Asia/Kolkata")
SEVEN_H = 25200


def week_missing_wednesday(in_progress=None):
    logs = {"PROJ-1": [raw_log(str(i), f"2026-10-{d}T09:00", SEVEN_H)
                       for i, d in enumerate(["26", "27", "29", "30"])]}
    data = raw_input(logs)
    if in_progress is not None:
        for tickets in in_progress.values():  # dated tickets count as evidence
            for t in tickets:
                t.setdefault("start", "2026-10-01")
        data["in_progress"] = in_progress
    return logs, data


def suggestions(result):
    return [f for f in result.findings if f.kind == "SUGGESTED_ENTRY"]


class SuggestionTests(unittest.TestCase):
    def test_sessions_then_even_split_of_remaining_target(self):
        _, data = week_missing_wednesday({"2026-10-28": [
            {"key": "PROJ-2", "summary": "Retry screen"},
            {"key": "PROJ-3", "summary": "Fix login"},
            {"key": "PROJ-4", "summary": "Docs"}]})
        sessions = [
            {"date": "2026-10-28", "issue_key": "PROJ-2", "seconds": 3 * 3600 + 200,
             "commits": ["Add retry backoff"]},
            {"date": "2026-10-28", "issue_key": "UTF-8", "seconds": 3600},  # unknown project
            {"date": "2026-10-27", "issue_key": "PROJ-2", "seconds": 3600},  # day not missing
        ]
        result = run_audit(data, config(), *WEEK, sessions=sessions)
        got = {f.issue_key: f.suggestion for f in suggestions(result)}
        self.assertEqual(set(got), {"PROJ-2", "PROJ-3", "PROJ-4"})
        self.assertEqual(got["PROJ-2"]["duration_seconds"], 3 * 3600)
        self.assertEqual(got["PROJ-2"]["comment"], "Add retry backoff")
        self.assertEqual(got["PROJ-3"]["duration_seconds"], 2 * 3600)  # 4h left / 2
        self.assertEqual(got["PROJ-3"]["comment"], "Fix login")
        self.assertEqual(got["PROJ-2"]["started"], "2026-10-28T09:00:00+05:30")
        self.assertEqual(got["PROJ-3"]["started"], "2026-10-28T12:00:00+05:30")
        report = render_report(result)
        self.assertIn("| 2026-10-28 | PROJ-2 | Suggested worklog: 3.00h · Add retry backoff |",
                      report)
        self.assertNotIn("claude", report.lower())

    def test_nothing_suggested_without_evidence_or_for_logged_days(self):
        _, data = week_missing_wednesday({"2026-10-27": [{"key": "PROJ-9", "summary": "x"}]})
        self.assertEqual(suggestions(run_audit(data, config(), *WEEK)), [])

    def test_accepted_suggestion_is_created_with_its_values(self):
        logs, data = week_missing_wednesday({"2026-10-28": [
            {"key": "PROJ-3", "summary": "Fix login"}]})
        cfg = config(writes_enabled=True)
        plan = plan_document(run_audit(data, cfg, *WEEK))
        p = next(p for p in plan["proposals"] if p["kind"] == "SUGGESTED_ENTRY")
        self.assertEqual(p["suggested_values"]["duration_seconds"], SEVEN_H)
        jira = FakeJira(logs)
        item = dict(proposal_id=p["proposal_id"], decision="approved", operation="create",
                    issue_key="PROJ-3", new_values=p["suggested_values"],
                    employee_confirmation="yes")
        out = CorrectionExecutor(jira, jira, cfg, USER).apply(
            plan, {"session_id": plan["session_id"], "corrections": [item]})
        self.assertEqual(out[0].status, "VERIFIED")
        self.assertEqual(len(jira.writes), 1)


    def test_totals_never_exceed_target_or_entry_limit(self):
        many = [{"key": f"PROJ-{i}", "summary": "t"} for i in range(10, 40)]
        _, data = week_missing_wednesday({"2026-10-28": many})
        sessions = [{"date": "2026-10-28", "issue_key": "PROJ-2", "seconds": 6 * 3600 + 2700},
                    {"date": "2026-10-28", "issue_key": "PROJ-3", "seconds": 5}]  # tiny: dropped
        got = suggestions(run_audit(data, config(), *WEEK, sessions=sessions))
        self.assertNotIn("PROJ-3", [f.issue_key for f in got])
        self.assertEqual(sum(f.suggestion["duration_seconds"] for f in got), SEVEN_H)
        self.assertEqual(got[-1].suggestion["started"], "2026-10-28T15:45:00+05:30")

        long = [{"date": "2026-10-28", "issue_key": "PROJ-2", "seconds": 10 * 3600}]
        got = suggestions(run_audit(week_missing_wednesday({})[1], config(), *WEEK,
                                    sessions=long))
        self.assertEqual([f.suggestion["duration_seconds"] for f in got], [SEVEN_H])

    def test_no_suggestion_starts_in_the_future(self):
        _, data = week_missing_wednesday({"2026-10-28": [{"key": "PROJ-3", "summary": "x"}]})
        now = datetime(2026, 10, 28, 8, 0, tzinfo=IST)
        self.assertEqual(suggestions(run_audit(data, config(), *WEEK, now=now)), [])

    def test_suggestion_cannot_be_moved_to_another_issue(self):
        logs, data = week_missing_wednesday({"2026-10-28": [{"key": "PROJ-3", "summary": "x"}]})
        cfg = config(writes_enabled=True)
        plan = plan_document(run_audit(data, cfg, *WEEK))
        p = next(p for p in plan["proposals"] if p["kind"] == "SUGGESTED_ENTRY")
        jira = FakeJira(logs)
        item = dict(proposal_id=p["proposal_id"], decision="approved", operation="create",
                    issue_key="OTHER-1", new_values=p["suggested_values"],
                    employee_confirmation="yes")
        out = CorrectionExecutor(jira, jira, cfg, USER).apply(
            plan, {"session_id": plan["session_id"], "corrections": [item]})
        self.assertEqual(out[0].status, "NOT APPLIED")
        self.assertEqual(jira.writes, [])


class GapFillTests(unittest.TestCase):
    def test_below_target_day_gets_only_the_gap_after_existing_time(self):
        logs = {"PROJ-1": [raw_log(str(i), f"2026-10-{d}T09:00", SEVEN_H)
                           for i, d in enumerate(["26", "27", "28", "29"])]
                + [raw_log("9", "2026-10-30T09:00", 4 * 3600)]}
        data = raw_input(logs)
        data["in_progress"] = {"2026-10-30": [{"key": "PROJ-5", "summary": "Docs",
                                               "end": "2026-10-31"}]}
        got = suggestions(run_audit(data, config(), *WEEK))
        self.assertEqual([(f.issue_key, f.suggestion["duration_seconds"]) for f in got],
                         [("PROJ-5", 3 * 3600)])
        self.assertEqual(got[0].suggestion["started"], "2026-10-30T13:00:00+05:30")

    def test_ticket_dates_exclude_and_catch_all_takes_the_rest(self):
        _, data = week_missing_wednesday({"2026-10-28": [
            {"key": "PROJ-3", "summary": "Closed", "end": "2026-10-27"}]})
        data["catch_all"] = [
            {"key": "OPS-1", "summary": "[Support] Old", "end": "2026-10-20"},
            {"key": "OPS-2", "summary": "[Support] Sprint 14", "start": "2026-10-26",
             "end": "2026-11-06"},
            {"key": "OPS-3", "summary": "[Support] Undated"}]
        got = suggestions(run_audit(data, config(), *WEEK))
        self.assertEqual([(f.issue_key, f.suggestion["duration_seconds"], f.suggestion["comment"])
                          for f in got], [("OPS-2", SEVEN_H, "[Support] Sprint 14")])

    def test_undated_open_ticket_without_activity_is_not_suggested(self):
        _, data = week_missing_wednesday({})
        data["in_progress"] = {"2026-10-28": [
            {"key": "PROJ-8", "summary": "Stale ticket"},            # no dates, no activity
            {"key": "PROJ-9", "summary": "Mentioned in Slack"}]}     # no dates, but evidence
        data["slack"] = {"messages": [{"ts": str(datetime(2026, 10, 28, 11, tzinfo=IST)
                                                 .timestamp()), "issue_keys": ["PROJ-9"]}]}
        got = suggestions(run_audit(data, config(), *WEEK))
        self.assertEqual([(f.issue_key, f.suggestion["duration_seconds"]) for f in got],
                         [("PROJ-9", SEVEN_H)])

    def test_start_time_is_written_in_the_jira_timezone(self):
        _, data = week_missing_wednesday({"2026-10-28": [{"key": "PROJ-3", "summary": "x"}]})
        got = suggestions(run_audit(data, config(jira_timezone="Asia/Muscat"), *WEEK))
        self.assertEqual(got[0].suggestion["started"], "2026-10-28T09:00:00+04:00")
        self.assertEqual(got[0].work_date, date(2026, 10, 28))


class ReviewFixTests(unittest.TestCase):
    def test_suggestion_plus_missing_day_create_cannot_exceed_target(self):
        logs, data = week_missing_wednesday({"2026-10-28": [{"key": "PROJ-3", "summary": "x"}]})
        cfg = config(writes_enabled=True)
        plan = plan_document(run_audit(data, cfg, *WEEK))
        sug = next(p for p in plan["proposals"] if p["kind"] == "SUGGESTED_ENTRY")
        gap = next(p for p in plan["proposals"] if p["kind"] == "MISSING_DAY")
        items = [dict(proposal_id=sug["proposal_id"], decision="approved", operation="create",
                      issue_key="PROJ-3", new_values=sug["suggested_values"],
                      employee_confirmation="yes"),
                 dict(proposal_id=gap["proposal_id"], decision="approved", operation="create",
                      issue_key="PROJ-1", employee_confirmation="yes",
                      new_values={"duration_seconds": SEVEN_H, "comment": "again",
                                  "started": "2026-10-28T09:00:00+05:30"})]
        jira = FakeJira(logs)
        out = CorrectionExecutor(jira, jira, cfg, USER).apply(
            plan, {"session_id": plan["session_id"], "corrections": items})
        self.assertEqual([o.status for o in out[:2]], ["VERIFIED", "NOT APPLIED"])
        self.assertIn("daily target", out[1].detail)
        self.assertEqual(len(jira.writes), 1)

    def test_jira_timezone_behind_never_moves_a_suggestion_to_another_day(self):
        _, data = week_missing_wednesday({"2026-10-28": [
            {"key": "PROJ-3", "summary": "a"}, {"key": "PROJ-4", "summary": "b"}]})
        got = suggestions(run_audit(data, config(jira_timezone="America/Los_Angeles"), *WEEK))
        for f in got:
            start = datetime.fromisoformat(f.suggestion["started"]).astimezone(IST)
            self.assertEqual(start.date(), date(2026, 10, 28))

    def test_session_on_already_logged_ticket_is_not_counted_twice(self):
        logs = {"PROJ-1": [raw_log(str(i), f"2026-10-{d}T09:00", SEVEN_H)
                           for i, d in enumerate(["26", "27", "28", "29"])]
                + [raw_log("9", "2026-10-30T09:00", 4 * 3600)]}
        sessions = [{"date": "2026-10-30", "issue_key": "PROJ-1", "seconds": 4 * 3600}]
        got = suggestions(run_audit(raw_input(logs), config(), *WEEK, sessions=sessions))
        self.assertEqual(got, [])

    def test_suggestions_never_end_in_the_future(self):
        _, data = week_missing_wednesday({"2026-10-28": [{"key": "PROJ-3", "summary": "x"}]})
        now = datetime(2026, 10, 28, 10, 0, tzinfo=IST)
        self.assertEqual(suggestions(run_audit(data, config(), *WEEK, now=now)), [])


class LocalSessionTests(unittest.TestCase):
    def test_commit_subjects_drop_claude_and_prefer_the_ticket(self):
        subjects = ["Update CLAUDE.md", "PROJ-2 add retry", "Bump deps",
                    "Fix x\n", "Co-Authored-By: someone"]
        self.assertEqual(pick_subjects(subjects, "PROJ-2"), ["PROJ-2 add retry"])
        self.assertEqual(pick_subjects(subjects, "PROJ-9"), ["PROJ-2 add retry", "Bump deps",
                                                             "Fix x"])

    def test_idle_gaps_are_not_counted(self):
        t = lambda m: datetime(2026, 10, 28, 10, 0, tzinfo=IST).replace(minute=m)  # noqa: E731
        self.assertEqual(active_seconds([t(0), t(10), t(40), t(45)]), 15 * 60)

    def test_scan_reads_only_metadata_and_groups_by_branch_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            proj.mkdir()
            rows = [{"timestamp": "2026-10-28T04:30:00Z", "gitBranch": "feature/proj-2-retry",
                     "cwd": "/nowhere", "message": {"content": "secret customer data"}},
                    {"timestamp": "2026-10-28T04:40:00Z", "gitBranch": "feature/proj-2-retry",
                     "cwd": "/nowhere"},
                    {"timestamp": "2026-10-28T05:00:00Z", "gitBranch": "main", "cwd": "/x"}]
            (proj / "s.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\nnot json\n")
            out = scan(Path(tmp), date(2026, 10, 26), date(2026, 10, 30), IST,
                       with_commits=False)
        self.assertEqual(out, [{"date": "2026-10-28", "issue_key": "PROJ-2", "seconds": 600,
                                "first": "2026-10-28T10:00:00+05:30", "commits": []}])
        self.assertNotIn("secret", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
