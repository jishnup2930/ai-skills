#!/usr/bin/env python3
"""Summarise the employee's local work sessions per day and Jira issue. Read-only.

Usage::

    local_sessions.py --start D --end D [--timezone TZ] [--projects-dir DIR]

Reads only the ``timestamp``, ``gitBranch`` and ``cwd`` fields of local session
files; conversation content is never read. The issue key comes from the git
branch name, and descriptions come from the employee's own commit subjects on
that branch. Prints ``{"sessions": [{"date", "issue_key", "seconds",
"first", "commits"}]}``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from worklog_core import load_config

PROJECTS_DIR = Path.home() / ".claude" / "projects"
KEY_IN_BRANCH = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9_]+-\d+)")
IDLE_GAP = timedelta(minutes=15)  # gaps longer than this are not counted as work
# Commit subjects that must not end up in a Jira worklog description.
EXCLUDED_SUBJECT = re.compile(r"claude|anthropic|co-authored", re.IGNORECASE)


def active_seconds(moments: list[datetime]) -> int:
    """Sum of gaps between consecutive events, skipping idle gaps."""
    moments = sorted(moments)
    return int(sum(((b - a) for a, b in zip(moments, moments[1:]) if b - a <= IDLE_GAP),
                   timedelta()).total_seconds())


def _events(path: Path):
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                o = json.loads(line)
                yield o["timestamp"], o.get("gitBranch") or "", o.get("cwd") or ""
            except (ValueError, KeyError, TypeError):
                continue


def pick_subjects(subjects: list[str], issue: str) -> list[str]:
    """Drop excluded subjects; prefer ones naming ``issue`` (base-branch commits may not)."""
    kept = [s.strip() for s in subjects if s.strip() and not EXCLUDED_SUBJECT.search(s)]
    named = [s for s in kept if issue.casefold() in s.casefold()]
    return named or kept


def _commits(cwd: str, branch: str, day: date, tz: ZoneInfo) -> list[str]:
    """Employee's own commit subjects on ``branch`` during ``day``. Empty on any error."""
    lo = datetime.combine(day, datetime.min.time(), tz)
    try:
        email = subprocess.run(["git", "-C", cwd, "config", "user.email"],
                               capture_output=True, text=True, timeout=10).stdout.strip()
        if not email:
            return []
        out = subprocess.run(
            ["git", "-C", cwd, "log", "--first-parent", "--author", email, "--format=%s",
             f"--since={lo.isoformat()}", f"--until={(lo + timedelta(days=1)).isoformat()}",
             "--end-of-options", branch],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    return [s for s in out.stdout.splitlines() if s.strip()] if out.returncode == 0 else []


def scan(projects_dir: Path, start: date, end: date, tz: ZoneInfo,
         with_commits: bool = True) -> list[dict]:
    groups: dict[tuple[date, str], list[datetime]] = defaultdict(list)
    origin: dict[tuple[date, str], tuple[str, str]] = {}
    for path in projects_dir.glob("*/*.jsonl"):
        for stamp, branch, cwd in _events(path):
            match = KEY_IN_BRANCH.search(branch)
            if not match:
                continue
            try:
                moment = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(tz)
            except ValueError:
                continue
            if not start <= moment.date() <= end:
                continue
            key = (moment.date(), match.group(1).upper())
            groups[key].append(moment)
            origin.setdefault(key, (cwd, branch))
    result = []
    for (day, issue), moments in sorted(groups.items()):
        seconds = active_seconds(moments)
        if seconds <= 0:
            continue
        cwd, branch = origin[(day, issue)]
        result.append({"date": day.isoformat(), "issue_key": issue, "seconds": seconds,
                       "first": min(moments).isoformat(),
                       "commits": pick_subjects(_commits(cwd, branch, day, tz), issue)
                       if with_commits else []})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--timezone", help="defaults to the configured timezone")
    parser.add_argument("--projects-dir", default=str(PROJECTS_DIR))
    args = parser.parse_args(argv)
    tz = args.timezone or load_config()["timezone"]
    sessions = scan(Path(args.projects_dir), date.fromisoformat(args.start),
                    date.fromisoformat(args.end), ZoneInfo(tz))
    print(json.dumps({"timezone": tz, "sessions": sessions}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
