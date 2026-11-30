# ai-skills

Free, open-source Claude Code skills. Each skill is its own plugin under
`plugins/`, and all of them are listed in one plugin marketplace.

| Skill | What it does |
|---|---|
| [jira-worklog](plugins/jira-worklog/README.md) | Checks your own Jira timesheet for a week, suggests what to log on short days, and writes worklogs only after you say yes |

## Install

In Claude Code:

```
/plugin marketplace add jishnup2930/ai-skills
/plugin install jira-worklog@ai-skills
```

Restart Claude Code, then run `/jira-worklog:jira-worklog`. Each skill's
README lists what it needs (for example, the Atlassian connector signed in as
you). Nothing here contains keys, IDs or site details: every connection uses
your own sign-in.

To update later: `/plugin marketplace update ai-skills`.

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
```

Tests use only the Python 3.11+ standard library and never contact Jira or
Slack.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Released under the [MIT licence](LICENSE).
