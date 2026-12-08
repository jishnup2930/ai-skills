# ai-skills

Free, open-source Claude Code skills. Each skill is its own plugin under
`plugins/`, and all of them are listed in one plugin marketplace.

| Skill | What it does |
|---|---|
| [jira-worklog](plugins/jira-worklog/README.md) | Checks your own Jira timesheet for a week, suggests what to log on short days, and writes worklogs only after you say yes |
| [daily-plan](plugins/daily-plan/README.md) | Reads your calendar, inbox, Slack mentions and Jira tickets and gives you what needs you, a timed plan for today and what can wait. Read-only |

## Get started

No GitHub account, clone, keys or IDs needed. Your Jira site, account,
Slack ID and ticket date fields all come from your own sign-ins.

**1. What you need**

- Claude Code
- Python 3.11 or newer, available as `python3`
- In claude.ai → Settings → Connectors:
  - **Atlassian**: sign in with your own Jira account (required)
  - **Slack**: sign in with your own account (optional)

**2. Install** in Claude Code:

```
/plugin marketplace add jishnup2930/ai-skills
/plugin install jira-worklog@ai-skills
/plugin install daily-plan@ai-skills
```

Install only the ones you want, then restart Claude Code. `daily-plan`
also uses the **Gmail** and **Google Calendar** connectors.

**3. Use it**

```
/jira-worklog                  # last Monday–Friday
/jira-worklog for last week
/daily-plan                    # today's plan
```

It asks about leave and half days, and whether to use Slack, then shows a
short report. Reply per item, for example `F2 yes, F3 skip`. Nothing is
written to Jira without your yes.

**Optional**

- **Catch-all ticket** (e.g. "[Operation] …"): create
  `~/.config/jira-worklog-auditor/config.json` containing
  ```json
  { "catch_all_jql": "assignee = currentUser() AND summary ~ \"Operation\"" }
  ```
- **Let Claude write the worklogs:** without this you get a list of changes
  to make in Jira yourself. To turn it on, follow
  [Turning on writes](plugins/jira-worklog/README.md#turning-on-writes).

**Updates**

```
/plugin marketplace update ai-skills
```

Then restart Claude Code.

## For teams

To give everyone in an organisation the plugin automatically, an admin can
add this to Claude Code managed settings:

```json
{
  "extraKnownMarketplaces": {
    "ai-skills": { "source": { "source": "github", "repo": "jishnup2930/ai-skills" } }
  },
  "enabledPlugins": { "jira-worklog@ai-skills": true }
}
```

## Layout

```
.claude-plugin/marketplace.json     # lists every plugin
plugins/<name>/
├── .claude-plugin/plugin.json      # name, version
├── README.md
├── hooks/                          # optional
└── skills/<name>/
    ├── SKILL.md
    ├── references/  scripts/  tests/
```

## Checks

```bash
claude plugin validate .
python3 -m unittest discover -s plugins/jira-worklog/skills/jira-worklog/tests -v
python3 -m unittest discover -s plugins/daily-plan/skills/daily-plan/tests -v
```

Tests use only the Python 3.11+ standard library and never contact Jira or
Slack.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Released under the [MIT licence](LICENSE).
