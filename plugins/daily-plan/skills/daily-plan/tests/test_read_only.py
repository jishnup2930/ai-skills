"""The skill must not be able to write anywhere: every known write tool is in disallowed-tools."""
import pathlib
import unittest

SKILL = pathlib.Path(__file__).resolve().parents[1] / "SKILL.md"

# Hand-maintained: a tool a connector adds later is not blocked until it is listed here
# and in SKILL.md. Some Atlassian names may not exist on every server; listing them is harmless.
WRITE_TOOLS = {
    "mcp__claude_ai_Gmail__": [
        "send_message", "reply", "forward", "create_draft", "update_draft", "delete_draft",
        "trash_message", "trash_thread", "untrash_message", "untrash_thread",
        "label_message", "label_thread", "unlabel_message", "unlabel_thread",
        "update_message_labels", "create_label", "update_label", "delete_label",
        "mark_message_spam", "mark_thread_spam", "unmark_message_spam", "unmark_thread_spam",
        "apply_sensitive_message_label", "apply_sensitive_thread_label",
        "download_gmail_attachment",
        # Full bodies are where customer data sits; the skill needs only summaries.
        "get_message", "get_thread", "get_draft", "list_drafts",
    ],
    "mcp__claude_ai_Google_Calendar__": [
        "create_event", "update_event", "delete_event", "respond_to_event",
    ],
    "mcp__claude_ai_Slack__": [
        "slack_send_message", "slack_send_message_draft", "slack_schedule_message",
        "slack_add_reaction", "slack_create_canvas", "slack_update_canvas",
        "slack_create_conversation", "slack_create_list", "slack_update_list",
        "slack_add_list_record", "slack_update_list_record", "slack_add_list_comment",
        "slack_update_list_comment", "slack_get_file_upload_url", "slack_complete_file_upload",
        "slack_search_public_and_private",
        "slack_read_thread", "slack_read_channel", "slack_read_file", "slack_read_canvas",
        "slack_read_list", "slack_read_list_comments",
    ],
    "mcp__claude_ai_Atlassian_MCP__": [
        "executeWrite", "executeDestructive", "createJiraIssue", "editJiraIssue",
        "transitionJiraIssue", "addOrEditJiraIssueComment", "executeRead", "addGraphContext",
    ],
    "mcp__claude-artifacts__": [
        "publish_version", "publish_files", "edit_version", "delete_artifact", "db_write",
        "upload_asset", "reply_comment", "reply_shared_comment", "copy_file", "create_from_type",
    ],
    "mcp__claude_ai_Claude_Docs__": ["batch", "update", "create", "delete", "export"],
    "mcp__claude_ai_Claude_Data__": ["share_connector", "share_live_queries"],
    "mcp__figma__": ["send_feedback", "use_figma", "create_new_file"],
    # Built-in tools that could save or send data elsewhere.
    # Agent/Skill would hand the work to something with its own, unblocked tools.
    "": ["Bash", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "Agent", "SendMessage", "Skill"],
}


def frontmatter():
    text = SKILL.read_text(encoding="utf-8")
    _, head, _ = text.split("---", 2)
    fields = {}
    for line in head.strip().splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


class ReadOnlyTest(unittest.TestCase):
    def test_every_write_tool_is_disallowed(self):
        disallowed = {t.strip() for t in frontmatter()["disallowed-tools"].split(",")}
        missing = [p + t for p, tools in WRITE_TOOLS.items() for t in tools if p + t not in disallowed]
        self.assertEqual(missing, [])

    def test_jira_search_gets_cloud_id(self):
        self.assertIn("cloudId", SKILL.read_text(encoding="utf-8"))

    def test_slack_uses_mention_modifier(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn('keywords: ["<@ID>"]', text)
        self.assertIn("mention search unverified", text)

    def test_jira_uses_status_category(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn('statusCategory = \\"In Progress\\"', text)
        self.assertNotIn("In Development", text)

    def test_follow_ups_do_not_read_again(self):
        self.assertIn("run `/daily-plan` again", SKILL.read_text(encoding="utf-8"))

    def test_missing_connector_gives_setup_steps(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn("claude.ai → Settings → Connectors", text)
        self.assertIn("then run `/mcp`", text)
        self.assertIn("No sources are connected", text)

    def test_read_only_for_whole_conversation(self):
        self.assertIn("for the rest of this conversation", SKILL.read_text(encoding="utf-8"))

    def test_runs_only_when_typed(self):
        self.assertEqual(frontmatter()["disable-model-invocation"], "true")


if __name__ == "__main__":
    unittest.main()
