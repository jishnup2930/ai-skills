#!/usr/bin/env python3
"""Stage A of the Jira Worklog Auditor: audit and propose. Read-only.

Usage::

    audit_worklogs.py range [--start D --end D] [--config PATH ...]
    audit_worklogs.py audit --input raw.json [--start D --end D]
                            [--leave D ...] [--half-day D ...] [--config PATH ...]
                            [--report report.md] [--plan plan.json]

``range`` prints the audit range, JQL and millisecond window to use with the
Jira MCP server. ``audit`` reads the raw MCP data Claude collected, runs every
validation and writes a Markdown report plus a JSON correction plan. This
script never contacts or modifies Jira.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import detectors as d
from worklog_core import (AuditorError, Worklog, default_date_range, hours,
                          load_config, normalise_input)

LOG = logging.getLogger("jira_worklog_auditor")


@dataclass
class Proposal:
    """A proposed correction. At Stage A nothing is approved."""

    proposal_id: str
    finding: d.Finding
    existing: str
    proposed: str
    reason: str
    approval_status: str = "AWAITING EMPLOYEE REVIEW"
    snapshots: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class AuditResult:
    """Everything the report and the correction plan need."""

    session_id: str
    account_id: str
    employee: str
    start: date
    end: date
    timezone: str
    worklogs: list[Worklog]
    days: list[d.DaySummary]
    findings: list[d.Finding]
    proposals: list[Proposal]
    warnings: list[str]
    other_authors_dropped: int
    daily_target_seconds: int = 25200
    half_day_leave: list[str] = field(default_factory=list)


def query_window(start: date, end: date, timezone: str) -> dict[str, Any]:
    """JQL and started-window for the MCP calls.

    JQL ``worklogDate`` is evaluated in the Jira user's profile timezone, so the
    window is padded by a day either side; exact filtering on the started
    timestamp happens in :func:`run_audit`.
    """
    tz = ZoneInfo(timezone)
    lo = datetime.combine(start - timedelta(days=1), datetime.min.time(), tz)
    hi = datetime.combine(end + timedelta(days=2), datetime.min.time(), tz)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "timezone": timezone,
        "jql": (f'worklogAuthor = currentUser() AND worklogDate >= '
                f'"{start - timedelta(days=1)}" AND worklogDate <= '
                f'"{end + timedelta(days=1)}" ORDER BY key ASC'),
        "startedAfter": int(lo.timestamp() * 1000),
        "startedBefore": int(hi.timestamp() * 1000),
        # Unix seconds for the Slack search `after`/`before` inputs.
        "slackAfter": str(int(lo.timestamp())),
        "slackBefore": str(int(hi.timestamp())),
    }


def _describe(log: Worklog) -> str:
    started = f"{log.started:%Y-%m-%d %H:%M}" if log.started else "unknown start"
    comment = (log.comment[:60] + "…") if len(log.comment) > 60 else log.comment
    return (f"{log.issue_key} #{log.worklog_id} · {hours(log.duration_seconds)} · "
            f"started {started} · \"{comment or '(no comment)'}\"")


_PROPOSED = {
    "AUTO_LOG": "Confirm it is valid, or give the correct values",
    "ENTRY_ABOVE_LIMIT": "Confirm the duration",
    "ABOVE_TARGET": "Review this day's entries",
    "BELOW_TARGET": "Log the missing time, or confirm leave",
    "MISSING_DAY": "Give issue, time and description, or confirm leave",
    "DUPLICATE": "Confirm both entries are genuine",
    "EMPTY_COMMENT": "Add a description",
    "INVALID_DATE": "Confirm the work date",
    "INCONSISTENT_METADATA": "Check this entry in Jira",
    "SUGGESTED_ENTRY": "Log this? (yes / edit / skip)",
}


def build_proposals(findings: list[d.Finding], worklogs: list[Worklog],
                    days: list[d.DaySummary]) -> list[Proposal]:
    """One proposal per finding. Proposed values are never invented."""
    by_id = {w.worklog_id: w for w in worklogs}
    by_day = {s.day: s for s in days}
    proposals = []
    for n, f in enumerate(findings, start=1):
        logs = [by_id[i] for i in f.worklog_ids if i in by_id]
        if logs:
            existing = "; ".join(_describe(w) for w in logs)
        elif f.work_date in by_day:
            s = by_day[f.work_date]
            existing = f"{f.work_date:%a %Y-%m-%d}: {hours(s.total_seconds)}, {s.entries} entries"
        else:
            existing = "—"
        reason = f.message + (f" ({'; '.join(f.evidence)})" if f.evidence else "")
        proposed = (f"Create {f.issue_key}: {f.message.split(': ', 1)[1]}"
                    if f.suggestion else _PROPOSED[f.kind])
        proposals.append(Proposal(
            f"F{n}", f, existing, proposed, reason,
            snapshots={w.worklog_id: w.snapshot() for w in logs}))
    return proposals


def run_audit(data: dict[str, Any], config: dict[str, Any], start: date,
              end: date, now: datetime | None = None,
              sessions: list[dict[str, Any]] | None = None) -> AuditResult:
    """Run every validation over raw MCP data. Pure: no I/O, no Jira writes."""
    if start > end:
        raise AuditorError("Start date is after end date")
    now = now or datetime.now(ZoneInfo(config["timezone"]))
    all_logs, warnings, dropped = normalise_input(data, config)
    # Group strictly by the started timestamp in the employee's timezone.
    logs = [w for w in all_logs if w.work_date and start <= w.work_date <= end]
    logs += [w for w in all_logs if w.work_date is None]
    days = d.summarise_days(logs, start, end, config)
    findings = (d.detect_day_issues(days, config)
                + d.detect_auto_logs(logs, config)
                + d.detect_long_entries(logs, config)
                + d.detect_duplicates(logs, config)
                + d.detect_other_issues(logs, config, now))
    warnings += d.add_slack_evidence(findings, data.get("slack"), config)
    in_progress = data.get("in_progress") or {}
    known = {w.issue_key.split("-")[0] for w in all_logs if w.issue_key}
    catch_all = data.get("catch_all") or []
    known |= {str(t.get("key", "")).upper().split("-")[0]
              for t in [*catch_all, *(t for ts in in_progress.values() for t in ts)]}
    logged = {s.day: s.total_seconds for s in days}
    slack = data.get("slack") if isinstance(data.get("slack"), dict) else {}
    worked = ({w.issue_key for w in logs}
              | {str(k).upper() for m in slack.get("messages") or [] if isinstance(m, dict)
                 for k in m.get("issue_keys") or []}
              | {str(s.get("issue_key", "")).upper() for s in sessions or []})
    by_key: dict[tuple[date, str], int] = {}
    for w in logs:
        if w.work_date:
            k = (w.work_date, w.issue_key)
            by_key[k] = by_key.get(k, 0) + w.duration_seconds
    findings += d.suggest_entries(findings, sessions or [], in_progress, catch_all,
                                  logged, known, config, now, worked, by_key)
    findings.sort(key=lambda f: (f.work_date or date.max, f.kind))
    user = data.get("user") or {}
    return AuditResult(
        session_id=str(uuid.uuid4()),
        account_id=user.get("accountId", ""),
        employee=user.get("displayName") or user.get("accountId", ""),
        start=start, end=end, timezone=config["timezone"],
        worklogs=logs, days=days, findings=findings,
        proposals=build_proposals(findings, logs, days),
        warnings=warnings, other_authors_dropped=dropped,
        daily_target_seconds=config["daily_target_seconds"],
        half_day_leave=sorted(config.get("half_day_leave", [])))


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def _cell(value: Any) -> str:
    """Make Jira-supplied text safe inside a single Markdown table cell or line."""
    text = re.sub(r"[\r\n]+", " ", str(value))
    return text.replace("\\", "\\\\").replace("|", "\\|")


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_None._\n"
    clean = [[_cell(c) for c in r] for r in rows]
    lines = ["| " + " | ".join(headers) + " |",
             "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in clean]
    return "\n".join(lines) + "\n"


def render_report(result: AuditResult) -> str:
    """Short Markdown report: totals, one row per day, one row per finding."""
    by_id = {w.worklog_id: w for w in result.worklogs}
    total = sum(w.duration_seconds for w in result.worklogs)
    out = [f"# Worklog audit — {result.start:%d %b} to {result.end:%d %b %Y}\n\n"]
    if result.warnings:
        out.append("> **Incomplete data — results may be wrong:**\n")
        out += [f"> - {_cell(w)}\n" for w in result.warnings]
        out.append("\n")
    out.append(f"{_cell(result.employee)} · {hours(total)} across "
               f"{len(result.worklogs)} worklogs ({result.timezone})\n\n")
    out.append(_table(["Date", "Day", "Hours", "Status"],
                      [[s.day.isoformat(), f"{s.day:%a}", hours(s.total_seconds), s.status]
                       for s in result.days]))
    out.append("\n## Findings\n\n")
    rows = []
    for p in result.proposals:
        f = p.finding
        problem = f.message + (f" ({'; '.join(f.evidence)})" if f.evidence else "")
        logs = [by_id[i] for i in f.worklog_ids if i in by_id]
        if len(logs) == 1 and f.kind not in ("BELOW_TARGET", "ABOVE_TARGET"):
            c = logs[0].comment
            problem += f' — "{c[:40] + "…" if len(c) > 40 else c}"' if c else ""
        rows.append([p.proposal_id, str(f.work_date or "?"), f.issue_key or "—",
                     problem, _PROPOSED[f.kind]])
    out.append(_table(["ID", "Date", "Issue", "Problem", "Action"], rows)
               if rows else "No issues found.\n")
    out.append("\nNo Jira data has been changed.\n")
    return "".join(out)


def plan_document(result: AuditResult) -> dict[str, Any]:
    """Machine-readable plan used by validate_corrections.py at Stage B."""
    return {
        "session_id": result.session_id,
        "account_id": result.account_id,
        "generated_at": datetime.now(ZoneInfo(result.timezone)).isoformat(),
        "range": {"start": result.start.isoformat(), "end": result.end.isoformat(),
                  "timezone": result.timezone},
        "daily_target_seconds": result.daily_target_seconds,
        "half_day_leave": result.half_day_leave,
        "logged_by_day": {s.day.isoformat(): s.total_seconds for s in result.days},
        "proposals": [{
            "proposal_id": p.proposal_id,
            "kind": p.finding.kind,
            "confidence": p.finding.confidence,
            "work_date": p.finding.work_date.isoformat() if p.finding.work_date else None,
            "issue_key": p.finding.issue_key,
            "worklog_ids": p.finding.worklog_ids,
            "existing": p.existing,
            "proposed": p.proposed,
            "reason": p.reason,
            "approval_status": p.approval_status,
            "snapshots": p.snapshots,
            "suggested_values": p.finding.suggestion or None,
        } for p in result.proposals],
    }


def _resolve_range(args: argparse.Namespace, tz: str) -> tuple[date, date]:
    if bool(args.start) != bool(args.end):
        raise AuditorError("Provide both --start and --end, or neither")
    if args.start:
        return date.fromisoformat(args.start), date.fromisoformat(args.end)
    return default_date_range(datetime.now(ZoneInfo(tz)).date())


FIELD_ID = re.compile(r"[a-z0-9_]+")  # e.g. duedate, customfield_12345; anything else is a display name
DETECT_FIELDS_JQL = "assignee = currentUser() ORDER BY updated DESC"


def ticket_fields(config: dict[str, Any], response: Any = None) -> dict[str, Any]:
    """Resolve the configured ticket date fields to Jira field IDs.

    Field IDs differ per Jira site, so the config holds display names such as
    "Target start". An evidence-view search lists custom fields by name with
    their ID, which is where the IDs come from. Names that cannot be found are
    returned under ``notFound`` and simply not used.
    """
    by_name: dict[str, str] = {}
    data = response.get("data", response) if isinstance(response, dict) else {}
    issues = data.get("issues") if isinstance(data, dict) else None
    # searchJiraIssuesUsingJql nests issues under "nodes"; executeRead returns a plain list.
    nodes = issues.get("nodes") or [] if isinstance(issues, dict) else issues or []
    for issue in nodes:
        custom = (issue.get("fields") or {}).get("customFields") or {}
        for name, f in custom.items():
            if isinstance(f, dict) and isinstance(f.get("id"), str):
                by_name.setdefault(name, f["id"])
    out: dict[str, Any] = {"ticketFields": ["summary"], "start": [], "end": [], "notFound": []}
    for side in ("start", "end"):
        for name in config["ticket_date_fields"][side]:
            fid = name if FIELD_ID.fullmatch(name) else by_name.get(name)
            if fid is None:
                out["notFound"].append(name)
                continue
            out[side].append({"name": name, "id": fid})
            if fid not in out["ticketFields"]:
                out["ticketFields"].append(fid)
    return out


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["range", "fields", "audit"])
    parser.add_argument("--input", help="raw MCP data collected by Claude (JSON)")
    parser.add_argument("--config", action="append", default=[],
                        help="override config file(s), merged in order")
    parser.add_argument("--timezone", help="employee timezone, e.g. Europe/London")
    parser.add_argument("--jira-timezone",
                        help="Jira profile timezone; suggested start times are written in it")
    parser.add_argument("--start", help="YYYY-MM-DD (custom range)")
    parser.add_argument("--end", help="YYYY-MM-DD (custom range)")
    parser.add_argument("--leave", action="append", default=[],
                        help="employee leave day YYYY-MM-DD (repeatable)")
    parser.add_argument("--half-day", action="append", default=[],
                        help="half-day leave YYYY-MM-DD: target is halved (repeatable)")
    parser.add_argument("--sessions", help="local_sessions.py output (JSON)")
    parser.add_argument("--report", help="write Markdown report here")
    parser.add_argument("--plan", help="write JSON correction plan here")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        overrides: dict[str, Any] = {}
        if args.timezone:
            overrides["timezone"] = args.timezone
        if args.jira_timezone:
            ZoneInfo(args.jira_timezone)  # fail early on an unknown name
            overrides["jira_timezone"] = args.jira_timezone
        config = load_config(args.config, overrides)
        leave = {date.fromisoformat(d).isoformat() for d in args.leave}
        config["leave_days"] = sorted(set(config["leave_days"]) | leave)
        half = {date.fromisoformat(d).isoformat() for d in args.half_day}
        config["half_day_leave"] = sorted(set(config.get("half_day_leave", [])) | half)
        start, end = _resolve_range(args, config["timezone"])
        if start > end:
            raise AuditorError("Start date is after end date")
        if args.command == "range":
            window = query_window(start, end, config["timezone"])
            window["slackEnabled"] = bool(config.get("slack_evidence", True))
            if config["catch_all_jql"]:
                window["catchAllJql"] = config["catch_all_jql"]
            names = [*config["ticket_date_fields"]["start"], *config["ticket_date_fields"]["end"]]
            if all(FIELD_ID.fullmatch(n) for n in names):
                window["ticketFields"] = ticket_fields(config)["ticketFields"]
            else:
                window["detectFieldsJql"] = DETECT_FIELDS_JQL
            statuses = ", ".join(f'"{x}"' for x in config["in_progress_statuses"])
            window["inProgressJql"] = {
                day.isoformat(): (f'assignee WAS currentUser() ON "{day}" AND status WAS IN '
                                  f'({statuses}) ON "{day}" ORDER BY key ASC')
                for day in (start + timedelta(days=i) for i in range((end - start).days + 1))
                if day.weekday() < 5}
            print(json.dumps(window, indent=2))
            return 0
        if not args.input:
            raise AuditorError(f"--input is required for {args.command}")
        if args.command == "fields":
            response = json.loads(Path(args.input).read_text(encoding="utf-8"))
            print(json.dumps(ticket_fields(config, response), indent=2))
            return 0
        data = json.loads(Path(args.input).read_text(encoding="utf-8"))
        sessions = []
        if args.sessions:
            doc = json.loads(Path(args.sessions).read_text(encoding="utf-8"))
            if doc.get("timezone") != config["timezone"]:
                raise AuditorError(f"sessions file uses timezone {doc.get('timezone')!r}, "
                                   f"audit uses {config['timezone']!r}; re-run local_sessions.py")
            sessions = doc.get("sessions", [])
        result = run_audit(data, config, start, end, sessions=sessions)
    except (AuditorError, ValueError, OSError, ZoneInfoNotFoundError) as exc:
        LOG.error("%s", exc)
        return 2
    report = render_report(result)
    if args.report:
        Path(args.report).write_text(report, encoding="utf-8")
    if args.plan:
        Path(args.plan).write_text(json.dumps(plan_document(result), indent=2),
                                   encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
