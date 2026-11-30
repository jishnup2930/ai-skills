#!/usr/bin/env python3
"""PreToolUse guard: the Atlassian executeWrite tool may only write worklogs.

Reads the hook event from stdin. Allows the call (no output) only when the
operation name is exactly ``addOrEditJiraIssueWorklog``; anything else,
including unreadable input, is denied.
"""

import json
import sys

ALLOWED = "addOrEditJiraIssueWorklog"


def decide(raw: str) -> str | None:
    """Return a deny JSON string, or None to allow."""
    try:
        name = json.loads(raw).get("tool_input", {}).get("name")
    except (ValueError, AttributeError):
        name = None
    if name == ALLOWED:
        return None
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"jira-worklog only allows worklog writes "
                                    f"({ALLOWED}) through the Jira connector",
    }})


if __name__ == "__main__":
    out = decide(sys.stdin.read())
    if out:
        print(out)
