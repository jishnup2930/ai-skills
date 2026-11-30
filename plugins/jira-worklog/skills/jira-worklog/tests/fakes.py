"""Test helpers: raw worklog builders and an in-memory fake Jira adapter.

All data here is synthetic. Nothing in the test suite contacts Jira.
"""

from __future__ import annotations

import copy
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import worklog_core  # noqa: E402
from worklog_core import load_config  # noqa: E402

# Isolate tests from any organisation or employee config on this machine.
os.environ.pop(worklog_core.CONFIG_ENV_VAR, None)
worklog_core.USER_CONFIG_PATH = Path(os.devnull) / "absent.json"

USER = {"accountId": "user-1", "displayName": "Test Employee"}
WEEK = (date(2026, 10, 26), date(2026, 10, 30))  # Monday to Friday


def config(**overrides: Any) -> dict[str, Any]:
    """Default configuration with optional top-level overrides."""
    return load_config(overrides=overrides)


def raw_log(wid: str, started: str, seconds: int, *, created: str | None = None,
            comment: str = "Worked on feature", author: dict | None = None,
            update_author: dict | None = None) -> dict[str, Any]:
    """A raw worklog in the Jira REST/MCP shape. Times are IST (+0530)."""
    created = created or started
    return {
        "id": wid,
        "author": author or USER,
        "updateAuthor": update_author or author or USER,
        "started": f"{started}:00.000+0530",
        "created": f"{created}:00.000+0530",
        "updated": f"{created}:00.000+0530",
        "timeSpentSeconds": seconds,
        "comment": comment,
    }


def raw_input(logs_by_issue: dict[str, list[dict]], errors: list[str] | None = None
              ) -> dict[str, Any]:
    """Audit input document as Claude assembles it from MCP responses."""
    return {
        "user": USER,
        "issues": [{"key": key, "summary": f"Summary of {key}",
                    "pages": [{"startAt": 0, "total": len(logs), "worklogs": logs}]}
                   for key, logs in logs_by_issue.items()],
        "errors": errors or [],
    }


class FakeJira:
    """In-memory reader + writer that records every write call."""

    def __init__(self, logs_by_issue: dict[str, list[dict]], page_size: int = 100,
                 fail_reads: bool = False, fail_writes: bool = False,
                 corrupt_writes: bool = False) -> None:
        self.logs = copy.deepcopy(logs_by_issue)
        self.page_size = page_size
        self.fail_reads = fail_reads
        self.fail_writes = fail_writes
        self.corrupt_writes = corrupt_writes
        self.writes: list[dict[str, Any]] = []
        self.read_calls: list[tuple[str, int]] = []

    def list_worklogs(self, issue_key: str, start_at: int, max_results: int) -> dict:
        self.read_calls.append((issue_key, start_at))
        if self.fail_reads:
            raise ConnectionError("Jira API returned 503")
        logs = self.logs.get(issue_key, [])
        size = min(max_results, self.page_size)
        return {"startAt": start_at, "maxResults": size, "total": len(logs),
                "worklogs": copy.deepcopy(logs[start_at:start_at + size])}

    def add_or_edit_worklog(self, issue_key, time_spent, started, comment,
                            worklog_id=None) -> dict:
        self.writes.append({"issue_key": issue_key, "time_spent": time_spent,
                            "started": started, "comment": comment,
                            "worklog_id": worklog_id})
        if self.fail_writes:
            raise ConnectionError("Jira API returned 500")
        from worklog_core import parse_duration
        seconds = parse_duration(time_spent) if time_spent else None
        if self.corrupt_writes and seconds:
            seconds += 60  # Jira silently stores something else
        logs = self.logs.setdefault(issue_key, [])
        if worklog_id:
            record = next(r for r in logs if r["id"] == worklog_id)
        else:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000%z")
            record = {"id": f"new-{len(self.writes)}", "author": USER,
                      "updateAuthor": USER, "created": now, "updated": now,
                      "comment": "", "timeSpentSeconds": 0, "started": started}
            logs.append(record)
        if seconds:
            record["timeSpentSeconds"] = seconds
        if started:
            record["started"] = started
        if comment is not None:
            record["comment"] = comment
        return {"id": record["id"]}
