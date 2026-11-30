"""Shared building blocks for the Jira Worklog Auditor.

Contains configuration loading, the Jira adapter interface, paginated
retrieval, normalisation of raw Jira worklogs, date-range helpers and
duration formatting. Nothing in this module writes to Jira.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable, Protocol
from zoneinfo import ZoneInfo

LOG = logging.getLogger("jira_worklog_auditor")

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = SKILL_DIR / "config" / "defaults.json"
CONFIG_ENV_VAR = "JIRA_WORKLOG_AUDITOR_CONFIG"
USER_CONFIG_PATH = Path("~/.config/jira-worklog-auditor/config.json")
# Safety switches only the organisation (defaults + env-listed files) may set.
ORG_ONLY_KEYS = ("writes_enabled", "deletion_allowed", "slack_evidence")
ISSUE_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]+-\d+$")
JIRA_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.000%z"


class AuditorError(Exception):
    """Base class for all auditor errors."""


class ConfigError(AuditorError):
    """Raised when configuration is missing or invalid."""


class RetrievalError(AuditorError):
    """Raised when Jira data could not be fetched completely."""


# --------------------------------------------------------------------------
# Adapter interface. The live implementation is Claude calling the
# Jira MCP server (see references/audit-rules.md for the operation mapping);
# unit tests inject fakes.
# --------------------------------------------------------------------------


class WorklogReader(Protocol):
    """Read-only access to the authenticated employee's Jira data."""

    def list_worklogs(self, issue_key: str, start_at: int,
                      max_results: int) -> dict[str, Any]:
        """Return one page: ``{"startAt", "maxResults", "total", "worklogs"}``."""


class WorklogWriter(Protocol):
    """Write access. Maps to the MCP ``addOrEditJiraIssueWorklog`` operation."""

    def add_or_edit_worklog(self, issue_key: str, time_spent: str,
                            started: str, comment: str | None,
                            worklog_id: str | None = None) -> dict[str, Any]:
        """Create (no ``worklog_id``) or edit a worklog; return the stored record."""


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_config_file(path: str | Path) -> dict[str, Any]:
    path = Path(path).expanduser()
    if not path.is_file():
        LOG.info("Config override %s not found; skipping", path)
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    return data


def load_config(override_paths: Iterable[str | Path] = (),
                overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Load configuration, later sources overriding earlier ones.

    Order: shipped defaults, organisation files listed in the
    ``JIRA_WORKLOG_AUDITOR_CONFIG`` environment variable, the employee file
    ``~/.config/jira-worklog-auditor/config.json``, explicit ``override_paths``,
    then ``overrides``. Missing files are skipped.

    ``ORG_ONLY_KEYS`` (the write and delete switches) are taken only from the
    defaults, the organisation files and ``overrides``; employee files and
    ``--config`` cannot switch writes on.
    """
    config = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    env_paths = [p for p in os.environ.get(CONFIG_ENV_VAR, "").split(os.pathsep) if p]
    for path in env_paths:
        config = _deep_merge(config, _read_config_file(path))
    org_values = {k: config.get(k) for k in ORG_ONLY_KEYS}
    for path in [USER_CONFIG_PATH, *override_paths]:
        extra = _read_config_file(path)
        ignored = [k for k in ORG_ONLY_KEYS if k in extra]
        if ignored:
            LOG.warning("Ignoring %s in %s: only the organisation can set it",
                        ", ".join(ignored), path)
        config = _deep_merge(config, extra)
    config.update(org_values)
    if overrides:
        config = _deep_merge(config, overrides)
    try:
        ZoneInfo(config["timezone"])
    except Exception as exc:  # zoneinfo raises several error types
        raise ConfigError(f"Unknown timezone {config.get('timezone')!r}") from exc
    for key in ("daily_target_seconds", "individual_limit_seconds"):
        value = config.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ConfigError(f"{key} must be a positive integer")
    return config


# --------------------------------------------------------------------------
# Dates and durations
# --------------------------------------------------------------------------


def default_date_range(today: date) -> tuple[date, date]:
    """Monday–Friday of the previous calendar week (also when today is Monday)."""
    this_monday = today - timedelta(days=today.weekday())
    start = this_monday - timedelta(days=7)
    return start, start + timedelta(days=4)


def parse_time_of_day(value: str) -> time:
    """Parse ``HH:MM`` into a :class:`datetime.time`."""
    return datetime.strptime(value, "%H:%M").time()


def parse_timestamp(value: str | None) -> datetime | None:
    """Parse a Jira timestamp such as ``2026-01-01T09:00:00.000+0000``."""
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    # Normalise +0530 to +05:30 so every supported Python version parses it.
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def format_jira_timestamp(value: datetime) -> str:
    """Format a timezone-aware datetime the way Jira expects for ``started``."""
    return value.strftime(JIRA_TIMESTAMP_FORMAT)


_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([wdhms])", re.IGNORECASE)
# Jira defaults: 1d = 8h, 1w = 5d. Only used when seconds are absent.
_UNIT_SECONDS = {"w": 5 * 8 * 3600, "d": 8 * 3600, "h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> int | None:
    """Parse a Jira duration string (``2h 30m``) into seconds."""
    parts = _DURATION_PART.findall(text or "")
    if not parts or _DURATION_PART.sub("", text).strip():
        return None
    return int(sum(float(n) * _UNIT_SECONDS[u.lower()] for n, u in parts))


def seconds_to_jira(seconds: int) -> str:
    """Format seconds as a Jira ``timeSpent`` string using hours and minutes."""
    if seconds <= 0 or seconds % 60:
        raise ValueError("Duration must be a positive whole number of minutes")
    hours, minutes = divmod(seconds // 60, 60)
    return " ".join(p for p in (f"{hours}h" if hours else "",
                                f"{minutes}m" if minutes else "") if p)


def hours(seconds: int) -> str:
    """Human-readable hours, e.g. ``7.50h``."""
    return f"{seconds / 3600:.2f}h"


# --------------------------------------------------------------------------
# Normalised model
# --------------------------------------------------------------------------


@dataclass
class Worklog:
    """A normalised worklog with timestamps converted to the employee's timezone."""

    worklog_id: str
    issue_key: str
    issue_summary: str
    author_id: str
    author_name: str
    started: datetime | None
    created: datetime | None
    updated: datetime | None
    duration_seconds: int
    comment: str
    update_author_id: str = ""
    update_author_name: str = ""
    property_keys: list[str] = field(default_factory=list)
    data_problems: list[str] = field(default_factory=list)

    @property
    def work_date(self) -> date | None:
        """Date used for grouping: always the started timestamp."""
        return self.started.date() if self.started else None

    def snapshot(self) -> dict[str, Any]:
        """Values used to detect whether the record changed after the audit."""
        return {
            "worklog_id": self.worklog_id,
            "issue_key": self.issue_key,
            "started": self.started.isoformat() if self.started else None,
            "duration_seconds": self.duration_seconds,
            "comment": self.comment,
            "updated": self.updated.isoformat() if self.updated else None,
        }


def adf_to_text(node: Any) -> str:
    """Flatten an Atlassian Document Format node (or plain string) to text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return " ".join(filter(None, (adf_to_text(n) for n in node))).strip()
    if isinstance(node, dict):
        kind = node.get("type")
        if kind == "text":
            return node.get("text", "")
        if kind in ("mention", "emoji"):
            return str((node.get("attrs") or {}).get("text", ""))
        if kind == "hardBreak":
            return " "
        return adf_to_text(node.get("content"))
    return str(node)


def _person(raw: Any) -> tuple[str, str]:
    if not isinstance(raw, dict):
        return "", ""
    return (str(raw.get("accountId") or raw.get("id") or ""),
            str(raw.get("displayName") or raw.get("name") or ""))


def normalise_worklog(raw: dict[str, Any], issue_key: str, issue_summary: str,
                      tz: ZoneInfo) -> Worklog:
    """Convert one raw Jira/MCP worklog into a :class:`Worklog`.

    Problems are recorded on the object rather than raised, so one bad record
    never hides the rest of the audit.
    """
    problems: list[str] = []

    def local(key: str) -> datetime | None:
        value = parse_timestamp(raw.get(key))
        if value is None:
            problems.append(f"missing or unparseable '{key}' timestamp")
            return None
        return value.astimezone(tz)

    seconds = raw.get("timeSpentSeconds")
    if not isinstance(seconds, int):
        seconds = parse_duration(str(raw.get("timeSpent") or ""))
    if seconds is None:
        problems.append("missing or unparseable duration")
        seconds = 0
    author_id, author_name = _person(raw.get("author"))
    upd_id, upd_name = _person(raw.get("updateAuthor"))
    props = raw.get("properties") or []
    return Worklog(
        worklog_id=str(raw.get("id", "")),
        issue_key=issue_key,
        issue_summary=issue_summary,
        author_id=author_id,
        author_name=author_name,
        started=local("started"),
        created=local("created"),
        updated=local("updated"),
        duration_seconds=seconds,
        comment=adf_to_text(raw.get("comment")).strip(),
        update_author_id=upd_id,
        update_author_name=upd_name,
        property_keys=[p.get("key", "") for p in props if isinstance(p, dict)],
        data_problems=problems,
    )


# --------------------------------------------------------------------------
# Retrieval
# --------------------------------------------------------------------------


def fetch_all_pages(reader: WorklogReader, issue_key: str,
                    page_size: int = 100) -> list[dict[str, Any]]:
    """Fetch every page of worklogs for one issue.

    Raises :class:`RetrievalError` if the API fails or the pages do not add up
    to the reported total, so the caller can report incomplete data.
    """
    pages: list[dict[str, Any]] = []
    start_at = 0
    while True:
        try:
            page = reader.list_worklogs(issue_key, start_at, page_size)
        except Exception as exc:
            raise RetrievalError(f"{issue_key}: worklog fetch failed at offset "
                                 f"{start_at}: {exc}") from exc
        pages.append(page)
        batch = page.get("worklogs") or []
        start_at += len(batch)
        total = page.get("total")
        if not batch or page.get("isLast") is True:
            break
        if total is not None and start_at >= total:
            break
    if total is not None and start_at < total:
        raise RetrievalError(f"{issue_key}: received {start_at} of {total} worklogs")
    return pages


def normalise_input(data: dict[str, Any], config: dict[str, Any]
                    ) -> tuple[list[Worklog], list[str], int]:
    """Normalise the raw-input document collected from the MCP server.

    Expected shape (see references/audit-rules.md)::

        {"user": {"accountId": ..., "displayName": ...},
         "issues": [{"key": ..., "summary": ..., "pages": [<page>, ...]}],
         "errors": ["..."]}

    Returns ``(own_worklogs, data_warnings, other_authors_dropped)``. Worklogs by
    other people are dropped here and never reach the report.
    """
    tz = ZoneInfo(config["timezone"])
    user_id = (data.get("user") or {}).get("accountId")
    if not user_id:
        raise RetrievalError("Authenticated user accountId is missing; "
                             "cannot restrict the audit to the employee's own data")
    warnings = [str(e) for e in data.get("errors") or []]
    worklogs: list[Worklog] = []
    dropped = 0
    seen_issues: set[str] = set()
    seen_ids: set[tuple[str, str]] = set()
    for issue in data.get("issues") or []:
        key = str(issue.get("key", ""))
        if key in seen_issues:
            warnings.append(f"{key}: issue appears more than once in the input")
        seen_issues.add(key)
        pages = issue.get("pages") or []
        raw_logs = [w for p in pages for w in (p.get("worklogs") or [])]
        unique = {str(w.get("id", "")) for w in raw_logs}
        totals = [p.get("total") for p in pages if p.get("total") is not None]
        if totals and len(unique) < max(totals):
            warnings.append(f"{key}: only {len(unique)} of {max(totals)} "
                            "worklogs were retrieved (incomplete pagination)")
        elif not totals and pages and pages[-1].get("isLast") is not True:
            warnings.append(f"{key}: could not confirm all worklog pages were retrieved")
        for raw in raw_logs:
            ident = (key, str(raw.get("id", "")))
            if ident in seen_ids:
                warnings.append(f"{key}: worklog {ident[1]} appears more than once; "
                                "counted once")
                continue
            seen_ids.add(ident)
            log = normalise_worklog(raw, key, str(issue.get("summary", "")), tz)
            if log.author_id != user_id:
                dropped += 1
                continue
            worklogs.append(log)
    return worklogs, warnings, dropped


def day_target(config: dict[str, Any], day: str) -> int:
    """Target seconds for one YYYY-MM-DD day: half the daily target on a half-day leave."""
    target = config["daily_target_seconds"]
    return target // 2 if day in config.get("half_day_leave", []) else target
