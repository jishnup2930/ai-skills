# Skills

Each directory here is a self-contained Claude Code plugin. Its skills live
in `skills/<skill-name>/SKILL.md` inside it.

| Skill | Purpose | Invoke | Requires |
|---|---|---|---|
| [jira-worklog](jira-worklog/README.md) | Check your own Jira timesheet for a week, suggest what to log on short days, and fix worklogs only after you say yes | `/jira-worklog:jira-worklog` | Atlassian MCP connector, signed in as yourself |

## Invoking skills

Claude Code namespaces plugin skills as `/<plugin>:<skill>`. Type `/` and
start typing the skill name to find it. Add arguments after the command, for
example:

```
/jira-worklog:jira-worklog 2026-10-19 2026-10-23
```

To install a skill yourself (if your administrator has not done it for you):

```
/plugin marketplace add jishnup2930/ai-skills
/plugin install jira-worklog@company-ai-skills
```

To add a new skill, see [CONTRIBUTING.md](../CONTRIBUTING.md).
