"""Stage B safeguards: no write without explicit, per-item, current approval."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fakes import USER, WEEK, FakeJira, config, raw_input, raw_log
from audit_worklogs import plan_document, run_audit
from validate_corrections import ApprovalError, CorrectionExecutor

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
EIGHT_H = 8 * 3600


def setup(**cfg):
    """Audit a week with one 8h entry; return (jira, plan, config)."""
    logs = {"PROJ-456": [raw_log("101", "2026-10-27T09:00", EIGHT_H,
                                 created="2026-10-27T17:00", comment="API work")]}
    cfg = config(**cfg)
    result = run_audit(raw_input(logs), cfg, *WEEK)
    plan = plan_document(result)
    return FakeJira(logs), plan, cfg


def proposal_for(plan, kind):
    return next(p for p in plan["proposals"] if p["kind"] == kind)


def approval(plan, **item):
    return {"session_id": plan["session_id"], "corrections": [item]}


def update_item(plan, decision="approved", confirmation="Yes, change it to 6h"):
    pid = proposal_for(plan, "ENTRY_ABOVE_LIMIT")["proposal_id"]
    return dict(proposal_id=pid, decision=decision, operation="update",
                issue_key="PROJ-456", worklog_id="101",
                new_values={"duration_seconds": 6 * 3600},
                employee_confirmation=confirmation)


def status(outcomes, pid):
    return next(o for o in outcomes if o.proposal_id == pid)


class ApprovalTests(unittest.TestCase):
    def run_exec(self, jira, plan, cfg, approvals):
        return CorrectionExecutor(jira, jira, cfg, USER).apply(plan, approvals)

    def test_missing_confirmation_does_not_write(self):
        jira, plan, cfg = setup(writes_enabled=True)
        item = update_item(plan, confirmation="")
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "NOT APPLIED")
        self.assertEqual(jira.writes, [])

    def test_no_decision_leaves_everything_awaiting(self):
        jira, plan, cfg = setup(writes_enabled=True)
        out = self.run_exec(jira, plan, cfg, {"session_id": plan["session_id"]})
        self.assertTrue(all(o.status == "AWAITING APPROVAL" for o in out))
        self.assertEqual(jira.writes, [])

    def test_employee_rejects_correction(self):
        jira, plan, cfg = setup(writes_enabled=True)
        item = update_item(plan, decision="rejected")
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "REJECTED")
        self.assertEqual(jira.writes, [])

    def test_employee_approves_correction(self):
        jira, plan, cfg = setup(writes_enabled=True)
        item = update_item(plan)
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "VERIFIED")
        self.assertEqual(len(jira.writes), 1)
        self.assertEqual(jira.writes[0]["time_spent"], "6h")
        self.assertEqual(jira.writes[0]["worklog_id"], "101")
        # Approving one proposal does not approve the others.
        others = [o for o in out if o.proposal_id != item["proposal_id"]]
        self.assertTrue(others)
        self.assertTrue(all(o.status == "AWAITING APPROVAL" for o in others))

    def test_writes_disabled_blocks_even_approved_change(self):
        jira, plan, cfg = setup()  # shipped default: writes_enabled false
        item = update_item(plan)
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "BLOCKED")
        self.assertEqual(jira.writes, [])

    def test_worklog_changed_after_audit_aborts(self):
        jira, plan, cfg = setup(writes_enabled=True)
        jira.logs["PROJ-456"][0]["timeSpentSeconds"] = 5 * 3600  # edited elsewhere
        item = update_item(plan)
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "ABORTED")
        self.assertEqual(jira.writes, [])

    def test_failed_post_correction_verification(self):
        jira, plan, cfg = setup(writes_enabled=True)
        jira.corrupt_writes = True
        item = update_item(plan)
        result = status(self.run_exec(jira, plan, cfg, approval(plan, **item)),
                        item["proposal_id"])
        self.assertEqual(result.status, "VERIFICATION FAILED")
        self.assertTrue(result.mismatches)

    def test_jira_write_failure_is_reported(self):
        jira, plan, cfg = setup(writes_enabled=True)
        jira.fail_writes = True
        item = update_item(plan)
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "FAILED")

    def test_jira_read_failure_before_write_is_reported(self):
        jira, plan, cfg = setup(writes_enabled=True)
        jira.fail_reads = True
        item = update_item(plan)
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        result = status(out, item["proposal_id"])
        self.assertEqual(result.status, "FAILED")
        self.assertIn("nothing was written", result.detail)
        self.assertEqual(jira.writes, [])

    def test_approval_from_another_session_is_refused(self):
        jira, plan, cfg = setup(writes_enabled=True)
        approvals = approval(plan, **update_item(plan))
        approvals["session_id"] = "an-earlier-session"
        with self.assertRaises(ApprovalError):
            self.run_exec(jira, plan, cfg, approvals)
        self.assertEqual(jira.writes, [])

    def test_worklog_not_in_proposal_is_refused(self):
        jira, plan, cfg = setup(writes_enabled=True)
        item = update_item(plan)
        item["worklog_id"] = "999"
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "NOT APPLIED")
        self.assertEqual(jira.writes, [])

    def test_delete_is_refused(self):
        jira, plan, cfg = setup(writes_enabled=True, deletion_allowed=True)
        item = update_item(plan)
        item["operation"] = "delete"
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "NOT APPLIED")
        self.assertEqual(jira.writes, [])

    def test_create_for_missing_day_requires_every_employee_value(self):
        jira, plan, cfg = setup(writes_enabled=True)
        pid = proposal_for(plan, "MISSING_DAY")["proposal_id"]
        item = dict(proposal_id=pid, decision="approved", operation="create",
                    issue_key="PROJ-789", employee_confirmation="Yes, log it",
                    new_values={"duration_seconds": 7 * 3600,
                                "started": "2026-10-26T09:00:00+05:30"})
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, pid).status, "NOT APPLIED")  # no comment
        self.assertEqual(jira.writes, [])

        item["new_values"]["comment"] = "Sprint planning"
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, pid).status, "VERIFIED")
        self.assertEqual(jira.writes[0]["started"], "2026-10-26T09:00:00.000+0530")

    def test_confirmed_valid_entry_is_not_written(self):
        jira, plan, cfg = setup(writes_enabled=True)
        item = update_item(plan)
        item["operation"] = "none"
        out = self.run_exec(jira, plan, cfg, approval(plan, **item))
        self.assertEqual(status(out, item["proposal_id"]).status, "CONFIRMED VALID")
        self.assertEqual(jira.writes, [])

    def test_blank_session_ids_do_not_match(self):
        jira, plan, cfg = setup(writes_enabled=True)
        plan["session_id"] = ""
        with self.assertRaises(ApprovalError):
            self.run_exec(jira, plan, cfg, {"session_id": "", "corrections": []})

    def test_other_users_identity_is_refused(self):
        jira, plan, cfg = setup(writes_enabled=True)
        other = {"accountId": "user-2", "displayName": "Someone Else"}
        with self.assertRaises(ApprovalError):
            CorrectionExecutor(jira, jira, cfg, other).apply(
                plan, approval(plan, **update_item(plan)))
        self.assertEqual(jira.writes, [])

    def test_two_approvals_for_one_worklog_write_once(self):
        jira, plan, cfg = setup(writes_enabled=True)
        first = update_item(plan)
        second = dict(first, proposal_id=proposal_for(plan, "ABOVE_TARGET")["proposal_id"],
                      new_values={"duration_seconds": 5 * 3600})
        approvals = {"session_id": plan["session_id"], "corrections": [first, second]}
        out = self.run_exec(jira, plan, cfg, approvals)
        self.assertEqual(status(out, first["proposal_id"]).status, "VERIFIED")
        self.assertEqual(status(out, second["proposal_id"]).status, "NOT APPLIED")
        self.assertEqual(len(jira.writes), 1)

    def test_create_only_for_gaps_inside_the_audit_range(self):
        jira, plan, cfg = setup(writes_enabled=True)
        values = {"duration_seconds": 3600, "comment": "Planning",
                  "started": "2026-10-26T09:00:00+05:30"}
        auto = proposal_for(plan, "ENTRY_ABOVE_LIMIT")["proposal_id"]
        missing = proposal_for(plan, "MISSING_DAY")["proposal_id"]
        cases = [
            dict(proposal_id=auto, new_values=values),  # wrong kind of finding
            dict(proposal_id=missing, new_values=dict(values, started="2030-01-07T09:00:00+05:30")),
        ]
        for case in cases:
            item = dict(case, decision="approved", operation="create",
                        issue_key="PROJ-789", employee_confirmation="yes")
            out = self.run_exec(jira, plan, cfg, approval(plan, **item))
            self.assertEqual(status(out, case["proposal_id"]).status, "NOT APPLIED")
        repeated = dict(proposal_id=missing, new_values=values, decision="approved",
                        operation="create", issue_key="proj-789",
                        employee_confirmation="yes")
        out = self.run_exec(jira, plan, cfg, {"session_id": plan["session_id"],
                                              "corrections": [repeated, repeated]})
        self.assertEqual([o.status for o in out if o.proposal_id == missing],
                         ["VERIFIED", "NOT APPLIED"])
        self.assertEqual(len(jira.writes), 1)
        self.assertEqual(jira.writes[0]["issue_key"], "PROJ-789")

    def test_non_default_timezone_audit_can_still_be_corrected(self):
        logs = {"PROJ-456": [raw_log("101", "2026-10-27T09:00", EIGHT_H,
                                     created="2026-10-27T17:00", comment="API work")]}
        result = run_audit(raw_input(logs), config(timezone="Europe/London"), *WEEK)
        plan = plan_document(result)
        jira = FakeJira(logs)
        out = CorrectionExecutor(jira, jira, config(writes_enabled=True), USER).apply(
            plan, approval(plan, **update_item(plan)))
        self.assertEqual(status(out, update_item(plan)["proposal_id"]).status, "VERIFIED")

    def test_day_above_target_lists_its_worklogs_for_correction(self):
        logs = {"PROJ-1": [raw_log("1", "2026-10-29T09:00", 4 * 3600,
                                   created="2026-10-29T13:00", comment="A"),
                           raw_log("2", "2026-10-29T13:30", 4 * 3600,
                                   created="2026-10-29T17:30", comment="B")]}
        cfg = config(writes_enabled=True)
        plan = plan_document(run_audit(raw_input(logs), cfg, *WEEK))
        day = proposal_for(plan, "ABOVE_TARGET")
        self.assertEqual(day["worklog_ids"], ["1", "2"])
        item = dict(proposal_id=day["proposal_id"], decision="approved",
                    operation="update", issue_key="PROJ-1", worklog_id="2",
                    new_values={"duration_seconds": 3 * 3600},
                    employee_confirmation="Yes, 3h for B")
        jira = FakeJira(logs)
        out = CorrectionExecutor(jira, jira, cfg, USER).apply(plan, approval(plan, **item))
        self.assertEqual(status(out, day["proposal_id"]).status, "VERIFIED")

    def test_employee_config_cannot_enable_writes(self):
        import worklog_core
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / "mine.json"
            own.write_text(json.dumps({"writes_enabled": True, "deletion_allowed": True,
                                       "timezone": "Europe/London"}))
            cfg = worklog_core.load_config([own])
            self.assertFalse(cfg["writes_enabled"])
            self.assertFalse(cfg["deletion_allowed"])
            self.assertEqual(cfg["timezone"], "Europe/London")  # other keys still apply
            org = Path(tmp) / "org.json"
            org.write_text(json.dumps({"writes_enabled": True}))
            os.environ[worklog_core.CONFIG_ENV_VAR] = str(org)
            try:
                self.assertTrue(worklog_core.load_config()["writes_enabled"])
            finally:
                del os.environ[worklog_core.CONFIG_ENV_VAR]


class CliTests(unittest.TestCase):
    """The CLI path Claude uses: precheck prints MCP calls, verify checks them."""

    def run_cli(self, *args, org_config=None):
        env = {k: v for k, v in os.environ.items() if k != "JIRA_WORKLOG_AUDITOR_CONFIG"}
        env["HOME"] = tempfile.gettempdir()  # ignore any real employee config
        if org_config:
            env["JIRA_WORKLOG_AUDITOR_CONFIG"] = str(org_config)
        return subprocess.run([sys.executable, str(SCRIPTS / "validate_corrections.py"),
                               *args], capture_output=True, text=True, env=env)

    def test_precheck_and_verify(self):
        jira, plan, _ = setup()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "override.json").write_text(json.dumps({"writes_enabled": True}))
            (tmp / "plan.json").write_text(json.dumps(plan))
            (tmp / "approvals.json").write_text(json.dumps(
                approval(plan, **update_item(plan))))
            (tmp / "fresh.json").write_text(json.dumps(raw_input(jira.logs)))
            pre = self.run_cli("precheck", "--plan", str(tmp / "plan.json"),
                               "--approvals", str(tmp / "approvals.json"),
                               "--fresh", str(tmp / "fresh.json"),
                               org_config=tmp / "override.json")
            self.assertEqual(pre.returncode, 0, pre.stderr)
            ops = json.loads(pre.stdout)
            self.assertEqual(ops["operations"][0]["tool"], "addOrEditJiraIssueWorklog")
            self.assertEqual(ops["operations"][0]["inputs"],
                             {"issueIdOrKey": "PROJ-456", "worklogId": "101",
                              "timeSpent": "6h"})
            (tmp / "ops.json").write_text(pre.stdout)
            # Before the write is made, verification must fail.
            ver = self.run_cli("verify", "--operations", str(tmp / "ops.json"),
                               "--fresh", str(tmp / "fresh.json"))
            self.assertEqual(ver.returncode, 1)
            jira.add_or_edit_worklog("PROJ-456", "6h", None, None, "101")
            (tmp / "after.json").write_text(json.dumps(raw_input(jira.logs)))
            ver = self.run_cli("verify", "--operations", str(tmp / "ops.json"),
                               "--fresh", str(tmp / "after.json"))
            self.assertEqual(ver.returncode, 0, ver.stdout)

    def test_precheck_refuses_when_writes_disabled(self):
        _, plan, _ = setup()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "plan.json").write_text(json.dumps(plan))
            (tmp / "approvals.json").write_text(json.dumps(
                approval(plan, **update_item(plan))))
            (tmp / "fresh.json").write_text(json.dumps(raw_input({})))
            pre = self.run_cli("precheck", "--plan", str(tmp / "plan.json"),
                               "--approvals", str(tmp / "approvals.json"),
                               "--fresh", str(tmp / "fresh.json"))
            self.assertEqual(pre.returncode, 1)
            self.assertEqual(json.loads(pre.stdout)["operations"], [])

    def test_precheck_refuses_another_users_refetch(self):
        jira, plan, _ = setup()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "org.json").write_text(json.dumps({"writes_enabled": True}))
            (tmp / "plan.json").write_text(json.dumps(plan))
            (tmp / "approvals.json").write_text(json.dumps(
                approval(plan, **update_item(plan))))
            fresh = raw_input(jira.logs)
            fresh["user"] = {"accountId": "user-2"}
            (tmp / "fresh.json").write_text(json.dumps(fresh))
            pre = self.run_cli("precheck", "--plan", str(tmp / "plan.json"),
                               "--approvals", str(tmp / "approvals.json"),
                               "--fresh", str(tmp / "fresh.json"),
                               org_config=tmp / "org.json")
            self.assertEqual(pre.returncode, 2)
            self.assertIn("not for the audited employee", pre.stderr)


if __name__ == "__main__":
    unittest.main()
