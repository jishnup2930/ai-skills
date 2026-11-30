"""Pure detection rules for the Jira Worklog Auditor.

Every function takes normalised :class:`Worklog` objects plus configuration
and returns :class:`Finding` objects. Findings describe evidence; they never
declare a worklog definitely wrong.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any

from zoneinfo import ZoneInfo

from worklog_core import ISSUE_KEY_RE, Worklog, day_target, hours, parse_time_of_day

HIGH = "HIGH CONFIDENCE"
POSSIBLE = "POSSIBLE"
NORMAL = "NORMAL"


@dataclass
class Finding:
    """One audit observation with its evidence."""

    kind: str
    message: str
    evidence: list[str] = field(default_factory=list)
    confidence: str = ""
    work_date: date | None = None
    issue_key: str = ""
    worklog_ids: list[str] = field(default_factory=list)
    # SUGGESTED_ENTRY only: {"duration_seconds", "started", "comment"}.
    suggestion: dict[str, Any] = field(default_factory=dict)


@dataclass
class DaySummary:
    """Totals for one calendar day in the audit range."""

    day: date
    total_seconds: int
    entries: int
    status: str  # MISSING, BELOW TARGET, MET, ABOVE TARGET, HOLIDAY, LEAVE, WEEKEND
    worklog_ids: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Automatic / suspicious worklogs
# --------------------------------------------------------------------------


def _matches_account(log: Worklog, accounts: list[str]) -> str | None:
    wanted = {a.casefold() for a in accounts}
    for label, value in (("author", log.author_id), ("author", log.author_name),
                         ("update author", log.update_author_id),
                         ("update author", log.update_author_name)):
        if value and value.casefold() in wanted:
            return f"{label} '{value}' is a configured automation account"
    return None


def _outside_hours(moment: datetime, config: dict[str, Any]) -> bool:
    start = parse_time_of_day(config["working_hours"]["start"])
    end = parse_time_of_day(config["working_hours"]["end"])
    return moment.weekday() >= 5 or not start <= moment.time() <= end


def _batch_members(worklogs: list[Worklog], config: dict[str, Any]) -> set[str]:
    """Worklog IDs created in a burst (many entries within a few seconds)."""
    window = timedelta(seconds=config["batch_creation"]["window_seconds"])
    minimum = config["batch_creation"]["min_entries"]
    created = sorted((w for w in worklogs if w.created), key=lambda w: w.created)
    members: set[str] = set()
    for i, first in enumerate(created):
        group = [w for w in created[i:] if w.created - first.created <= window]
        if len(group) >= minimum:
            members.update(w.worklog_id for w in group)
    return members


def classify_auto_log(log: Worklog, config: dict[str, Any],
                      batch_ids: set[str]) -> tuple[str, list[str]]:
    """Return ``(confidence, evidence)`` for one worklog."""
    strong: list[str] = []
    weak: list[str] = []
    account = _matches_account(log, config["automation_accounts"])
    if account:
        strong.append(account)
    comment = log.comment.casefold()
    for marker in config["automation_markers"]:
        if marker.casefold() in comment:
            strong.append(f"comment contains automation marker '{marker}'")
    for key in set(log.property_keys) & set(config["automation_property_keys"]):
        strong.append(f"worklog property '{key}' is a configured automation marker")

    if log.created and log.started:
        work_end = log.started + timedelta(seconds=log.duration_seconds)
        delay = log.created - work_end
        limit = timedelta(hours=config["late_creation_threshold_hours"])
        if delay > limit:
            weak.append(f"entered {delay.total_seconds() / 3600:.0f}h after the work")
    if log.created and _outside_hours(log.created, config):
        weak.append(f"created at {log.created:%a %H:%M}, outside configured "
                    "working hours")
    if log.worklog_id in batch_ids:
        weak.append("created in a burst together with other worklogs")

    if strong:
        return HIGH, strong + weak
    if weak:
        return POSSIBLE, weak
    return NORMAL, []


def detect_auto_logs(worklogs: list[Worklog], config: dict[str, Any]) -> list[Finding]:
    """Flag HIGH CONFIDENCE and POSSIBLE automatic worklogs."""
    batch_ids = _batch_members(worklogs, config)
    findings = []
    for log in worklogs:
        confidence, evidence = classify_auto_log(log, config, batch_ids)
        if confidence != NORMAL:
            findings.append(Finding("AUTO_LOG", "Possible auto-log",
                                    evidence, confidence, log.work_date,
                                    log.issue_key, [log.worklog_id]))
    return findings


# --------------------------------------------------------------------------
# Durations and days
# --------------------------------------------------------------------------


def detect_long_entries(worklogs: list[Worklog], config: dict[str, Any]) -> list[Finding]:
    """Flag individual worklogs strictly longer than the configured limit."""
    limit = config["individual_limit_seconds"]
    return [Finding("ENTRY_ABOVE_LIMIT",
                    f"Individual worklog is {hours(w.duration_seconds)} "
                    f"(limit {hours(limit)})",
                    ["exceeding the limit is not necessarily an error; "
                     "please verify the actual duration"],
                    work_date=w.work_date, issue_key=w.issue_key,
                    worklog_ids=[w.worklog_id])
            for w in worklogs if w.duration_seconds > limit]


def summarise_days(worklogs: list[Worklog], start: date, end: date,
                   config: dict[str, Any]) -> list[DaySummary]:
    """Totals per day, grouped by the started timestamp."""
    by_day: dict[date, list[Worklog]] = defaultdict(list)
    for w in worklogs:
        if w.work_date:
            by_day[w.work_date].append(w)
    holidays = set(config["holidays"])
    leave = set(config["leave_days"])
    half = set(config.get("half_day_leave", []))
    full = config["daily_target_seconds"]
    summaries = []
    day = start
    while day <= end:
        logs = by_day.get(day, [])
        total = sum(w.duration_seconds for w in logs)
        target = day_target(config, day.isoformat())
        if day.weekday() >= 5:
            status = "WEEKEND"
        elif day.isoformat() in holidays:
            status = "HOLIDAY"
        elif day.isoformat() in leave:
            status = "LEAVE"
        elif not logs:
            status = "MISSING"
        elif total < target:
            status = "BELOW TARGET"
        elif day.isoformat() in half and total <= full:
            status = "HALF DAY"  # anything from half to a full day is fine on a half-day leave
        elif total > target:
            status = "ABOVE TARGET"
        else:
            status = "MET"
        summaries.append(DaySummary(day, total, len(logs), status,
                                    [w.worklog_id for w in logs]))
        day += timedelta(days=1)
    return summaries


def detect_day_issues(days: list[DaySummary], config: dict[str, Any]) -> list[Finding]:
    """Missing, below-target and above-target weekdays."""
    findings = []
    for d in days:
        target = hours(day_target(config, d.day.isoformat()))
        if d.status == "MISSING":
            findings.append(Finding(
                "MISSING_DAY", "No worklog found", work_date=d.day))
        elif d.status == "BELOW TARGET":
            findings.append(Finding(
                "BELOW_TARGET", f"{hours(d.total_seconds)} logged of {target}", work_date=d.day,
                worklog_ids=d.worklog_ids))
        elif d.status == "ABOVE TARGET":
            findings.append(Finding(
                "ABOVE_TARGET", f"{hours(d.total_seconds)} logged of {target}",
                work_date=d.day,
                worklog_ids=d.worklog_ids))
    return findings


def add_slack_evidence(findings: list[Finding], slack: dict[str, Any] | None,
                       config: dict[str, Any]) -> list[str]:
    """Annotate missing/below-target days with the employee's own Slack activity.

    ``slack`` holds only ``{"messages": [{"ts", "channel", "issue_keys"}]}``;
    message text is never collected. Activity is a hint for the employee,
    never a proposed duration. Returns data warnings.
    """
    if not slack or not config.get("slack_evidence", True):
        return []
    if not isinstance(slack, dict):
        return ["Slack: data was not in the expected shape and was ignored"]
    tz = ZoneInfo(config["timezone"])
    by_day: dict[date, list[tuple[datetime, set[str]]]] = defaultdict(list)
    warnings = []
    for m in slack.get("messages") or []:
        try:
            moment = datetime.fromtimestamp(float(m["ts"]), tz)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            warnings.append("Slack: a message had no valid timestamp and was ignored")
            continue
        keys = {k for k in m.get("issue_keys") or [] if ISSUE_KEY_RE.match(str(k))}
        by_day[moment.date()].append((moment, keys))
    for f in findings:
        if f.kind not in ("MISSING_DAY", "BELOW_TARGET") or not f.work_date:
            continue
        acts = sorted(by_day.get(f.work_date, []), key=lambda a: a[0])
        if not acts:
            f.evidence.append("Slack: no activity")
            continue
        keys = sorted(set().union(*(k for _, k in acts)))
        f.evidence.append(
            f"Slack: {len(acts)} messages, {acts[0][0]:%H:%M}–{acts[-1][0]:%H:%M}"
            + (f", mentioning {', '.join(keys)}" if keys else ""))
    return warnings


QUARTER_HOUR = 900


def covers(ticket: dict[str, Any], day: date) -> bool:
    """True unless the ticket's start/end dates (YYYY-MM-DD, optional) exclude ``day``."""
    for key, outside in (("start", lambda d: day < d), ("end", lambda d: day > d)):
        try:
            if ticket.get(key) and outside(date.fromisoformat(str(ticket[key])[:10])):
                return False
        except ValueError:
            pass  # unparseable date: do not exclude on it
    return True


def suggest_entries(findings: list[Finding], sessions: list[dict[str, Any]],
                    in_progress: dict[str, list[dict[str, Any]]],
                    catch_all: list[dict[str, Any]], logged: dict[date, int],
                    known_projects: set[str], config: dict[str, Any],
                    now: datetime, worked_keys: set[str] = frozenset(),
                    logged_by_key: dict[tuple[date, str], int] | None = None) -> list[Finding]:
    """Suggested worklogs (time + description) that fill MISSING and BELOW_TARGET days.

    Only the gap is filled: time already logged counts toward the target.
    An In Progress ticket counts only if it has dates covering the day or is
    in ``worked_keys`` (the employee's own worklogs, Slack mentions or
    sessions in the period); an open ticket alone is not evidence of work.
    Order: session time per issue (largest first, each capped at the entry
    limit); then the rest split evenly across In Progress tickets; if there are
    none, the rest goes on the employee's catch-all ticket. A ticket is used
    only if its start/end dates cover the day. Session keys must belong to a
    project seen in the employee's Jira data. Start times are written in the
    Jira profile timezone (``jira_timezone``). Suggestions never start in the
    future, and every one still needs the employee's explicit go-ahead.
    """
    local_tz = ZoneInfo(config["timezone"])
    jira_tz = ZoneInfo(config.get("jira_timezone") or config["timezone"])
    logged_by_key = logged_by_key or {}
    limit = config["individual_limit_seconds"]
    day_start = parse_time_of_day(config["working_hours"]["start"])
    dated = {str(t.get("key", "")).upper(): t
             for t in [*catch_all, *(t for ts in in_progress.values() for t in ts)]}
    out = []
    for f in findings:
        if f.kind not in ("MISSING_DAY", "BELOW_TARGET") or not f.work_date:
            continue
        day = f.work_date.isoformat()
        tickets = {t["key"].upper(): t.get("summary", "") for t in in_progress.get(day, [])
                   if ISSUE_KEY_RE.match(str(t.get("key", "")).upper())
                   and covers(t, f.work_date)
                   and ((t.get("start") or t.get("end"))
                        or str(t["key"]).upper() in worked_keys)}
        raw: dict[str, tuple[int, str]] = {}
        for s in sessions:
            key = str(s.get("issue_key", "")).upper()
            if s.get("date") != day or not ISSUE_KEY_RE.match(key) \
                    or key.split("-")[0] not in known_projects \
                    or not covers(dated.get(key, {}), f.work_date):
                continue
            text = "; ".join(s.get("commits") or []) or tickets.get(key) or f"Work on {key}"
            prev = raw.get(key, (0, text))
            raw[key] = (prev[0] + int(s.get("seconds") or 0), prev[1])
        # Session time on a ticket already logged that day is most likely that work.
        raw = {k: (secs - logged_by_key.get((f.work_date, k), 0), text)
               for k, (secs, text) in raw.items()}
        entries: dict[str, tuple[int, str]] = {}
        left = day_target(config, day) - logged.get(f.work_date, 0)
        for key, (secs, text) in sorted(raw.items(), key=lambda kv: -kv[1][0]):
            secs = min(round(secs / QUARTER_HOUR) * QUARTER_HOUR, limit, left)
            if secs > 0:  # sessions under 7.5 min round to zero and are dropped
                entries[key] = (secs, text)
                left -= secs
        rest = sorted(k for k in tickets if k not in entries)
        if not rest and left >= QUARTER_HOUR:
            # A catch-all needs dates, so an old undated one is never picked.
            fallback = next((t for t in catch_all if (t.get("start") or t.get("end"))
                             and covers(t, f.work_date)
                             and ISSUE_KEY_RE.match(str(t.get("key", "")).upper())), None)
            if fallback:
                key = str(fallback["key"]).upper()
                tickets[key] = fallback.get("summary", "")
                rest = [key] if key not in entries else []
        n = min(len(rest), left // QUARTER_HOUR)
        if n:
            share = min(left // n // QUARTER_HOUR * QUARTER_HOUR, limit)
            for k in rest[:n]:
                entries[k] = (share, tickets[k] or f"Work on {k}")
        started = datetime.combine(f.work_date, day_start, jira_tz) \
            + timedelta(seconds=logged.get(f.work_date, 0))
        for key, (secs, text) in entries.items():
            end = started + timedelta(seconds=secs)
            # Skip what would end in the future or land on another local day
            # (when the Jira timezone is far from the employee's).
            if end > now or started.astimezone(local_tz).date() != f.work_date \
                    or (end - timedelta(seconds=1)).astimezone(local_tz).date() != f.work_date:
                started = end
                continue
            text = text if len(text) <= 250 else text[:249] + "…"
            out.append(Finding(
                "SUGGESTED_ENTRY", f"Suggested worklog: {hours(secs)} · {text}",
                work_date=f.work_date, issue_key=key,
                suggestion={"duration_seconds": secs, "started": started.isoformat(),
                            "comment": text}))
            started = end
    return out


# --------------------------------------------------------------------------
# Duplicates and other validations
# --------------------------------------------------------------------------


def detect_duplicates(worklogs: list[Worklog], config: dict[str, Any]) -> list[Finding]:
    """Pairs on the same issue with close start, similar duration and comment."""
    rules = config["duplicates"]
    window = timedelta(minutes=rules["start_window_minutes"])
    findings = []
    logs = sorted((w for w in worklogs if w.started), key=lambda w: w.started)
    for i, a in enumerate(logs):
        for b in logs[i + 1:]:
            if b.started - a.started > window:
                break
            if a.issue_key != b.issue_key:
                continue
            gap = abs(a.duration_seconds - b.duration_seconds)
            if gap > rules["duration_tolerance_seconds"]:
                continue
            similarity = SequenceMatcher(None, a.comment.casefold(),
                                         b.comment.casefold()).ratio()
            if similarity < rules["comment_similarity"]:
                continue
            minutes_apart = (b.started - a.started).total_seconds() / 60
            findings.append(Finding(
                "DUPLICATE", "Potential duplicate worklogs",
                [f"same issue {a.issue_key}",
                 f"started {minutes_apart:.0f} min apart",
                 f"durations differ by {gap // 60} min",
                 f"comment similarity {similarity:.0%}"],
                work_date=a.work_date, issue_key=a.issue_key,
                worklog_ids=[a.worklog_id, b.worklog_id]))
    return findings


def detect_other_issues(worklogs: list[Worklog], config: dict[str, Any],
                        now: datetime) -> list[Finding]:
    """Empty comments, invalid dates, bad metadata."""
    excluded = set(config["holidays"]) | set(config["leave_days"])
    findings = []

    def add(kind: str, log: Worklog, message: str, evidence: list[str]) -> None:
        findings.append(Finding(kind, message, evidence, work_date=log.work_date,
                                issue_key=log.issue_key, worklog_ids=[log.worklog_id]))

    for w in worklogs:
        if w.data_problems:
            add("INCONSISTENT_METADATA", w, "Incomplete worklog data", w.data_problems)
        if w.duration_seconds <= 0:
            add("INCONSISTENT_METADATA", w, "Worklog has no duration", [])
        if w.created and w.updated and w.updated < w.created:
            add("INCONSISTENT_METADATA", w, "Updated timestamp precedes created",
                [f"created {w.created:%Y-%m-%d %H:%M}, updated {w.updated:%Y-%m-%d %H:%M}"])
        if config["require_comment"] and not w.comment:
            add("EMPTY_COMMENT", w, "Worklog has no work description", [])
        if not w.started:
            continue
        if w.started > now:
            add("INVALID_DATE", w, "Worklog starts in the future",
                [f"started {w.started:%Y-%m-%d %H:%M}"])
        elif w.created and w.started > w.created + timedelta(hours=1):
            add("INVALID_DATE", w, "Work was logged before it started",
                [f"created {w.created:%Y-%m-%d %H:%M}, started {w.started:%Y-%m-%d %H:%M}"])
        if w.started.weekday() >= 5:
            add("INVALID_DATE", w, "Worklog on a weekend", [f"{w.started:%A}"])
        elif w.work_date.isoformat() in excluded:
            add("INVALID_DATE", w, "Worklog on a holiday or leave day",
                [w.work_date.isoformat()])
    return findings
