"""The plugin's PreToolUse hook allows only worklog writes."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[3] / "hooks" / "worklog_write_guard.py"


def run(payload: str) -> str:
    return subprocess.run([sys.executable, str(GUARD)], input=payload,
                          capture_output=True, text=True, check=True).stdout.strip()


class WriteGuardTests(unittest.TestCase):
    def test_only_exact_worklog_operation_is_allowed(self):
        self.assertEqual(run(json.dumps({"tool_input": {"name": "addOrEditJiraIssueWorklog"}})), "")
        for name in ["editJiraIssue", " addOrEditJiraIssueWorklog ",
                     "addOrEditJiraIssueWorklog\nx", 'a"b', None, 5]:
            out = json.loads(run(json.dumps({"tool_input": {"name": name}})))
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", name)

    def test_unreadable_input_is_denied(self):
        for payload in ["", "not json", "[]", '{"tool_input": "x"}']:
            out = json.loads(run(payload))
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", payload)

    def test_hook_denies_when_guard_cannot_run(self):
        hooks = json.loads((GUARD.parent / "hooks.json").read_text())
        cmd = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        out = subprocess.run(["bash", "-c", cmd], input='{"tool_input": {"name": "addOrEditJiraIssueWorklog"}}',
                             capture_output=True, text=True,
                             env={"PATH": "/usr/bin:/bin", "CLAUDE_PLUGIN_ROOT": "/nonexistent"}).stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
