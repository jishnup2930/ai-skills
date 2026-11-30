#!/usr/bin/env python3
"""Stage B of the Jira Worklog Auditor: approval validation, pre-write checks,
execution and post-write verification.

Usage::

    validate_corrections.py precheck --plan plan.json --approvals approvals.json
                                     --fresh fresh.json [--config PATH ...]
    validate_corrections.py verify --operations ops.json --fresh after.json
                                   [--created PROPOSAL_ID=WORKLOG_ID ...]

``precheck`` validates each employee decision against the Stage A plan and the
freshly re-fetched worklogs, and prints the exact MCP calls that are safe to
make. ``verify`` compares re-fetched worklogs with what was written. This
script never calls Jira itself; :class:`CorrectionExecutor` does the same steps
through an injected adapter (used by tests and any future direct adapter).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from worklog_core import (ISSUE_KEY_RE, day_target, AuditorError, RetrievalError, Worklog,
                          WorklogReader, WorklogWriter, fetch_all_pages,
                          format_jira_timestamp, load_config, normalise_input,
                          parse_timestamp, seconds_to_jira)

LOG = logging.getLogger("jira_worklog_auditor")

MCP_WRITE_OPERATION = "addOrEditJiraIssueWorklog"
# The inspected Jira MCP server exposes no worklog delete operation.
INTEGRATION_SUPPORTS_DELETE = False
MAX_DURATION_SECONDS = 24 * 3600
ALLOWED_FIELDS = {"duration_seconds", "started", "comment"}
# A new worklog may only fill a gap the audit found.
CREATE_KINDS = {"MISSING_DAY", "BELOW_TARGET", "SUGGESTED_ENTRY"}
# Local clock vs Jira server clock when checking a create really happened.
CLOCK_SKEW_TOLERANCE = timedelta(minutes=5)


class ApprovalError(AuditorError):
    """The employee decision does not authorise a write."""


class ChangedSinceAuditError(AuditorError):
    """The worklog no longer matches the audit snapshot."""


@dataclass
class Operation:
    """One validated, employee-approved write."""

    proposal_id: str
    operation: str  # "update" or "create"
    issue_key: str
    worklog_id: str | None
    new_values: dict[str, Any]
    snapshot: dict[str, Any] | None = None

    def claim_key(self) -> str:
        """One write per worklog, and one create per proposal, per batch."""
        return f"worklog:{self.worklog_id}" if self.worklog_id else f"create:{self.proposal_id}"

    def mcp_inputs(self) -> dict[str, Any]:
        """Inputs for the MCP ``addOrEditJiraIssueWorklog`` operation (minus cloudId)."""
        inputs: dict[str, Any] = {"issueIdOrKey": self.issue_key}
        if self.worklog_id:
            inputs["worklogId"] = self.worklog_id
        if "duration_seconds" in self.new_values:
            inputs["timeSpent"] = seconds_to_jira(self.new_values["duration_seconds"])
        if "started" in self.new_values:
            inputs["started"] = format_jira_timestamp(
                parse_timestamp(self.new_values["started"]))
        if "comment" in self.new_values:
            inputs["comment"] = self.new_values["comment"]
        return inputs


@dataclass
class Outcome:
    """Result for one proposal at Stage B."""

    proposal_id: str
    status: str
    detail: str = ""
    mismatches: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def _validate_values(values: dict[str, Any], required: set[str]) -> None:
    unknown = set(values) - ALLOWED_FIELDS
    if unknown:
        raise ApprovalError(f"unsupported fields: {sorted(unknown)}")
    missing = {k for k in required if values.get(k) in (None, "")}
    if missing:
        raise ApprovalError(f"employee has not provided: {sorted(missing)}")
    if not values:
        raise ApprovalError("no new values were approved")
    if "duration_seconds" in values:
        secs = values["duration_seconds"]
        if not isinstance(secs, int) or not 60 <= secs <= MAX_DURATION_SECONDS or secs % 60:
            raise ApprovalError("duration must be whole minutes between 1m and 24h")
    if "started" in values and parse_timestamp(values["started"]) is None:
        raise ApprovalError("started must be an ISO timestamp with a timezone offset")
    if "comment" in values and not str(values["comment"]).strip():
        raise ApprovalError("comment must not be empty")


def _check_in_range(started: str, plan: dict[str, Any]) -> None:
    rng = plan["range"]
    moment = parse_timestamp(started).astimezone(ZoneInfo(rng["timezone"]))
    if not date.fromisoformat(rng["start"]) <= moment.date() <= date.fromisoformat(rng["end"]):
        raise ApprovalError(f"started {moment:%Y-%m-%d} is outside the audit range")
    if moment > datetime.now(moment.tzinfo):
        raise ApprovalError("started is in the future")


def validate_decision(item: dict[str, Any], plan: dict[str, Any],
                      config: dict[str, Any]) -> Operation | Outcome:
    """Turn one employee decision into an :class:`Operation` or a no-write Outcome.

    Raises :class:`ApprovalError` when the decision does not authorise a write.
    """
    pid = str(item.get("proposal_id", ""))
    proposals = {p["proposal_id"]: p for p in plan["proposals"]}
    if pid not in proposals:
        raise ApprovalError(f"{pid or '(blank)'} is not a proposal from this audit")
    decision = item.get("decision")
    if decision == "rejected":
        return Outcome(pid, "REJECTED", "employee rejected this correction")
    if decision != "approved":
        raise ApprovalError("no explicit approval recorded")
    if not str(item.get("employee_confirmation", "")).strip():
        raise ApprovalError("approval has no employee confirmation text")
    op = item.get("operation")
    if op == "none":
        return Outcome(pid, "CONFIRMED VALID", "employee confirmed entry; no change")
    if op == "delete":
        if not (config.get("deletion_allowed") and INTEGRATION_SUPPORTS_DELETE):
            raise ApprovalError("deletion is not supported by the Jira MCP "
                                "integration or not permitted by policy; delete "
                                "the entry manually in Jira if required")
    if op not in ("update", "create"):
        raise ApprovalError(f"unknown operation {op!r}")
    issue = str(item.get("issue_key", "")).strip().upper()
    if not ISSUE_KEY_RE.match(issue):
        raise ApprovalError(f"invalid issue key {issue!r}")
    values = dict(item.get("new_values") or {})
    proposal = proposals[pid]
    if op == "create":
        if proposal["kind"] not in CREATE_KINDS:
            raise ApprovalError(f"a new worklog can only be created for a missing "
                                f"or below-target day, not for {proposal['kind']}")
        _validate_values(values, ALLOWED_FIELDS)
        _check_in_range(values["started"], plan)
        if proposal["kind"] == "SUGGESTED_ENTRY":
            # Time and description may be edited; ticket and day must stay as suggested.
            moment = parse_timestamp(values["started"]).astimezone(
                ZoneInfo(plan["range"]["timezone"]))
            if issue != proposal["issue_key"] or moment.date().isoformat() != proposal["work_date"]:
                raise ApprovalError("a suggested worklog can only be created on its suggested "
                                    "issue and date; use the missing-day item for anything else")
        return Operation(pid, op, issue, None, values)
    wid = str(item.get("worklog_id", ""))
    if wid not in proposal["worklog_ids"]:
        raise ApprovalError(f"worklog {wid!r} is not part of proposal {pid}")
    snapshot = proposal["snapshots"].get(wid)
    if snapshot is None or snapshot["issue_key"] != issue:
        raise ApprovalError(f"worklog {wid} does not belong to {issue}")
    _validate_values(values, set())
    return Operation(pid, op, issue, wid, values, snapshot)


def _comparable(key: str, value: Any) -> Any:
    """Timestamps compare as instants, so a timezone difference is not a change."""
    if key in ("started", "updated") and value:
        return datetime.fromisoformat(value)
    return value


def check_day_room(op: Operation, plan: dict[str, Any], created: dict[str, int]) -> str | None:
    """Refuse a create that would push its day past the daily target.

    Counts time already logged at audit time plus creates approved earlier in
    this run, so a suggestion and its missing-day item cannot both fill the
    same gap. Returns the day key to record on success (None if not a create
    or the plan predates this check).
    """
    if op.operation != "create" or "logged_by_day" not in plan:
        return None
    day = parse_timestamp(op.new_values["started"]).astimezone(
        ZoneInfo(plan["range"]["timezone"])).date().isoformat()
    room = (day_target(plan, day) - plan["logged_by_day"].get(day, 0)
            - created.get(day, 0))
    if op.new_values["duration_seconds"] > room:
        raise ApprovalError(f"{day} would exceed the daily target: only "
                            f"{max(room, 0) // 60}m left after time already logged "
                            "and approved in this run")
    return day


def precheck(op: Operation, current: Worklog | None) -> None:
    """Abort if the record to be edited has changed since the audit."""
    if op.operation == "create":
        return
    if current is None:
        raise ChangedSinceAuditError(f"worklog {op.worklog_id} no longer exists")
    now = current.snapshot()
    changed = [k for k in ("started", "duration_seconds", "comment", "updated")
               if _comparable(k, now[k]) != _comparable(k, op.snapshot[k])]
    if changed:
        raise ChangedSinceAuditError(
            f"worklog {op.worklog_id} changed since the audit: {', '.join(changed)}")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def verify(op: Operation, after: Worklog | None,
           not_before: datetime | None = None) -> list[str]:
    """Return a list of mismatches between what was written and what Jira holds."""
    if after is None:
        return ["worklog not found after write"]
    problems = []
    v = op.new_values
    if "duration_seconds" in v and after.duration_seconds != v["duration_seconds"]:
        problems.append(f"duration is {after.duration_seconds}s, expected "
                        f"{v['duration_seconds']}s")
    if "started" in v:
        expected = parse_timestamp(v["started"]).replace(second=0, microsecond=0)
        got = after.started.replace(second=0, microsecond=0) if after.started else None
        if got != expected:
            problems.append(f"started is {after.started}, expected {expected}")
    if "comment" in v and _norm(after.comment) != _norm(v["comment"]):
        problems.append("comment differs from the approved text")
    if after.issue_key != op.issue_key:
        problems.append(f"issue is {after.issue_key}, expected {op.issue_key}")
    snap = op.snapshot or {}
    if snap.get("started") and "started" not in v and after.started != _comparable(
            "started", snap["started"]):
        problems.append("started changed although it was not part of the approval")
    if "comment" in snap and "comment" not in v and _norm(after.comment) != _norm(
            snap["comment"]):
        problems.append("comment changed although it was not part of the approval")
    if (op.operation == "create" and not_before is not None
            and (after.created is None
                 or after.created < not_before - CLOCK_SKEW_TOLERANCE)):
        problems.append("worklog was not created by this correction")
    return problems


def find_worklog(data: dict[str, Any], issue_key: str, worklog_id: str,
                 config: dict[str, Any]) -> Worklog | None:
    """Find one of the employee's worklogs in a raw re-fetch document."""
    logs, _, _ = normalise_input(data, config)
    return next((w for w in logs if w.issue_key == issue_key
                 and w.worklog_id == worklog_id), None)


def check_session(plan: dict[str, Any], approvals: dict[str, Any]) -> None:
    """Approvals are only valid for the audit session that produced the plan."""
    if not plan.get("session_id") or approvals.get("session_id") != plan["session_id"]:
        raise ApprovalError("approvals belong to a different audit session; "
                            "re-run the audit and ask the employee again")


def check_user(plan: dict[str, Any], data: dict[str, Any]) -> None:
    """Re-fetched data must belong to the employee the audit was run for."""
    expected = plan.get("account_id")
    if not expected or (data.get("user") or {}).get("accountId") != expected:
        raise ApprovalError("re-fetched data is not for the audited employee")


def plan_config(config: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Use the timezone the audit ran in, so snapshots compare correctly."""
    return {**config, "timezone": plan["range"]["timezone"]}


# --------------------------------------------------------------------------
# Executor (adapter-driven)
# --------------------------------------------------------------------------


class CorrectionExecutor:
    """Applies approved corrections one at a time with pre- and post-checks."""

    def __init__(self, reader: WorklogReader, writer: WorklogWriter,
                 config: dict[str, Any], user: dict[str, str]) -> None:
        self.reader = reader
        self.writer = writer
        self.config = config
        self.user = user

    def _fetch(self, issue_key: str, worklog_id: str) -> Worklog | None:
        pages = fetch_all_pages(self.reader, issue_key)
        data = {"user": self.user, "issues": [{"key": issue_key, "pages": pages}]}
        return find_worklog(data, issue_key, worklog_id, self.config)

    def apply(self, plan: dict[str, Any], approvals: dict[str, Any]) -> list[Outcome]:
        """Process every employee decision; never writes without approval."""
        check_session(plan, approvals)
        check_user(plan, {"user": self.user})
        self.config = plan_config(self.config, plan)
        outcomes = []
        claimed: set[str] = set()
        created: dict[str, int] = {}
        for item in approvals.get("corrections") or []:
            outcomes.append(self._apply_one(item, plan, claimed, created))
        decided = {o.proposal_id for o in outcomes}
        outcomes += [Outcome(p["proposal_id"], "AWAITING APPROVAL")
                     for p in plan["proposals"] if p["proposal_id"] not in decided]
        return outcomes

    def _apply_one(self, item: dict[str, Any], plan: dict[str, Any],
                   claimed: set[str], created: dict[str, int]) -> Outcome:
        pid = str(item.get("proposal_id", ""))
        try:
            result = validate_decision(item, plan, self.config)
        except ApprovalError as exc:
            return Outcome(pid, "NOT APPLIED", str(exc))
        if isinstance(result, Outcome):
            return result
        op = result
        if not self.config.get("writes_enabled"):
            return Outcome(pid, "BLOCKED", "writes are disabled in configuration")
        if op.claim_key() in claimed:
            return Outcome(pid, "NOT APPLIED", "another approved change already "
                           "targets this worklog; re-run the audit for further edits")
        try:
            day = check_day_room(op, plan, created)
        except ApprovalError as exc:
            return Outcome(pid, "NOT APPLIED", str(exc))
        claimed.add(op.claim_key())
        if day:
            created[day] = created.get(day, 0) + op.new_values["duration_seconds"]
        started_at = datetime.now(ZoneInfo(self.config["timezone"]))
        try:
            if op.worklog_id:
                precheck(op, self._fetch(op.issue_key, op.worklog_id))
        except ChangedSinceAuditError as exc:
            return Outcome(pid, "ABORTED", str(exc))
        except RetrievalError as exc:
            return Outcome(pid, "FAILED", f"could not re-fetch before writing; "
                           f"nothing was written: {exc}")
        try:
            inputs = op.mcp_inputs()
            stored = self.writer.add_or_edit_worklog(
                op.issue_key, inputs.get("timeSpent"), inputs.get("started"),
                inputs.get("comment"), op.worklog_id)
        except Exception as exc:  # adapter/API failure
            LOG.error("Write failed for %s: %s", pid, exc)
            return Outcome(pid, "FAILED", f"write failed: {exc}")
        new_id = op.worklog_id or str((stored or {}).get("id", ""))
        try:
            after = self._fetch(op.issue_key, new_id) if new_id else None
        except AuditorError as exc:
            return Outcome(pid, "VERIFICATION FAILED", str(exc))
        mismatches = verify(op, after, started_at)
        if mismatches:
            return Outcome(pid, "VERIFICATION FAILED", "Jira does not hold the "
                           "approved values", mismatches)
        return Outcome(pid, "VERIFIED", f"worklog {new_id} verified")


# --------------------------------------------------------------------------
# CLI used by the skill (Claude performs the MCP calls)
# --------------------------------------------------------------------------


def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cmd_precheck(args: argparse.Namespace, config: dict[str, Any]) -> int:
    plan, approvals, fresh = _load(args.plan), _load(args.approvals), _load(args.fresh)
    check_session(plan, approvals)
    check_user(plan, fresh)
    config = plan_config(config, plan)
    operations, refused = [], []
    claimed: set[str] = set()
    created: dict[str, int] = {}
    for item in approvals.get("corrections") or []:
        pid = str(item.get("proposal_id", ""))
        try:
            result = validate_decision(item, plan, config)
            if isinstance(result, Outcome):
                refused.append(result.__dict__)
                continue
            if not config.get("writes_enabled"):
                raise ApprovalError("writes are disabled in configuration")
            if result.claim_key() in claimed:
                raise ApprovalError("another approved change already targets this "
                                    "worklog; re-run the audit for further edits")
            day = check_day_room(result, plan, created)
            if result.worklog_id:
                precheck(result, find_worklog(fresh, result.issue_key,
                                              result.worklog_id, config))
        except (ApprovalError, ChangedSinceAuditError) as exc:
            status = "ABORTED" if isinstance(exc, ChangedSinceAuditError) else "NOT APPLIED"
            refused.append(Outcome(pid, status, str(exc)).__dict__)
            continue
        claimed.add(result.claim_key())
        if day:
            created[day] = created.get(day, 0) + result.new_values["duration_seconds"]
        operations.append({"proposal_id": pid, "operation": result.operation,
                           "tool": MCP_WRITE_OPERATION, "inputs": result.mcp_inputs(),
                           "issue_key": result.issue_key,
                           "worklog_id": result.worklog_id,
                           "new_values": result.new_values,
                           "snapshot": result.snapshot})
    print(json.dumps({"session_id": plan["session_id"],
                      "account_id": plan["account_id"],
                      "timezone": config["timezone"],
                      "prechecked_at": datetime.now(ZoneInfo(config["timezone"])).isoformat(),
                      "operations": operations,
                      "not_applied": refused}, indent=2))
    return 0 if operations else 1


def cmd_verify(args: argparse.Namespace, config: dict[str, Any]) -> int:
    ops_doc, after = _load(args.operations), _load(args.fresh)
    check_user(ops_doc, after)
    config = {**config, "timezone": ops_doc["timezone"]}
    not_before = datetime.fromisoformat(ops_doc["prechecked_at"])
    created = dict(c.split("=", 1) for c in args.created)
    results, failed = [], False
    for raw in ops_doc["operations"]:
        op = Operation(raw["proposal_id"], raw["operation"], raw["issue_key"],
                       raw["worklog_id"], raw["new_values"], raw.get("snapshot"))
        wid = op.worklog_id or created.get(op.proposal_id)
        found = find_worklog(after, op.issue_key, wid, config) if wid else None
        mismatches = verify(op, found, not_before)
        failed |= bool(mismatches)
        results.append(Outcome(op.proposal_id,
                               "VERIFICATION FAILED" if mismatches else "VERIFIED",
                               f"worklog {wid}", mismatches).__dict__)
    print(json.dumps({"results": results}, indent=2))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["precheck", "verify"])
    parser.add_argument("--plan")
    parser.add_argument("--approvals")
    parser.add_argument("--fresh", required=True,
                        help="raw MCP re-fetch (same shape as the audit input)")
    parser.add_argument("--operations", help="precheck output (for verify)")
    parser.add_argument("--created", action="append", default=[],
                        help="PROPOSAL_ID=WORKLOG_ID returned by a create")
    parser.add_argument("--config", action="append", default=[])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        config = load_config(args.config)
        if args.command == "precheck":
            if not (args.plan and args.approvals):
                raise AuditorError("--plan and --approvals are required")
            return cmd_precheck(args, config)
        if not args.operations:
            raise AuditorError("--operations is required")
        return cmd_verify(args, config)
    except (AuditorError, ValueError, OSError, KeyError) as exc:
        LOG.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
