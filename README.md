# company-ai-skills

This is the company's central repository for Claude Code skills. Each skill
sits in its own plugin directory under `plugins/` and is packaged as its own Claude
Code plugin. They are all listed in one private plugin marketplace, so
administrators can distribute and version each skill separately.

## Why this repository exists

- **One trusted source.** Skills are reviewed, tested and versioned in one
  place instead of being copied between laptops.
- **Independent skills.** Each skill owns its instructions, references,
  scripts, tests and README. A change to one skill never needs a change to
  another.
- **Central distribution.** Administrators publish updates by merging to the
  default branch and bumping the version. Employees then get the update
  through the marketplace.

## Layout

```
company-ai-skills/
├── .claude-plugin/marketplace.json    # lists every plugin
├── README.md  CONTRIBUTING.md  .gitignore
└── plugins/
    ├── README.md                      # catalogue of available skills
    └── <plugin-name>/                 # one plugin per skill (the plugin root)
        ├── .claude-plugin/plugin.json # plugin manifest: name, version
        ├── README.md
        └── skills/
            └── <skill-name>/          # folder name = SKILL.md `name`
                ├── SKILL.md           # skill definition (YAML frontmatter + instructions)
                ├── references/        # detail loaded on demand by the skill
                ├── scripts/           # deterministic helpers (optional)
                └── tests/             # required when scripts exist
```

This is the standard Claude Code plugin layout: Claude Code discovers a
plugin's skills under `<plugin>/skills/<skill-name>/SKILL.md`. Repository-level files contain
no skill-specific logic.

## Available skills

See [plugins/README.md](plugins/README.md).

## Adding a skill

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: create
`plugins/<name>/` with its own manifest and README, and the skill in
`plugins/<name>/skills/<name>/` with `SKILL.md` and tests, add one
entry to `.claude-plugin/marketplace.json`, run validation, and open a pull
request.

## Running checks locally

```bash
claude plugin validate .                         # marketplace + every plugin
python3 -m unittest discover -s plugins/jira-worklog/skills/jira-worklog/tests -v
```

Tests use only the Python 3.11+ standard library.

## Distributing to the organisation

Adding files to GitHub does **not** install anything for anyone. An
administrator has to register the marketplace and enable plugins. The steps
are below.

### 1. Host the repository

Push this repository to a **private** GitHub repository, for example
`jishnup2930/ai-skills`. Every employee who installs from it needs read
access, because Claude Code clones it with the user's own git credentials. For
CI runners or users without GitHub accounts, use a plugin seed directory (see
the Claude Code docs, "Seed containers and CI").

### 2. Register the marketplace for everyone

The recommended route for Enterprise organisations without full MDM coverage
is server-managed settings. An Owner opens **claude.ai → Organization settings
→ Claude Code → Managed settings** and adds:

```json
{
  "extraKnownMarketplaces": {
    "company-ai-skills": {
      "source": { "source": "github", "repo": "jishnup2930/ai-skills" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": {
    "jira-worklog@company-ai-skills": true
  }
}
```

The same keys can be delivered through MDM or a `managed-settings.json` file
instead. Claude Code applies only one managed source per machine unless
`managedSourcesBehavior` is `"merge"`. To stop users adding other
marketplaces, also set `strictKnownMarketplaces` to an allowlist that includes
this repository (plus `{ "source": "skills-dir" }` if personal skill-directory
plugins should keep working).

The **claude.ai → Organization settings → Plugins** page is a separate route.
It controls plugins for claude.ai and Cowork, which reach Claude Code as
synced plugins. Pick one route per plugin so that employees don't end up with
two copies.

### 3. Roll out to employees

Plugins install at the start of each user's next Claude Code session. To
check on one machine, run `/plugin` and confirm that
`jira-worklog@company-ai-skills` is listed and enabled.

### 4. Configure Jira MCP access

The Jira Worklog Auditor depends on the **Atlassian MCP connector** and does
not bundle a server or any credentials. An administrator must:

- Enable the Atlassian connector for the organisation in claude.ai.
- Make sure each employee connects with **their own** Atlassian account
  (OAuth). Do not use a shared service account: the skill relies on
  `currentUser()` and on Jira's own permissions.
- Optionally set an organisation configuration file (automation accounts,
  holidays, `writes_enabled`). See
  [plugins/jira-worklog/README.md](plugins/jira-worklog/README.md#configuration).

### 5. Update a skill centrally

1. Make the change in a pull request, with tests passing and
   `claude plugin validate .` clean.
2. Bump `version` in that skill's `.claude-plugin/plugin.json`. Claude Code
   keeps users on the installed version until this field changes.
3. Merge to the default branch. Marketplaces with `autoUpdate: true` refresh
   in the background, and users can also run `/plugin marketplace update
   company-ai-skills`.

### 6. Manage versions

- Use semantic versioning per plugin, and tag releases as
  `<plugin>-v<version>` (for example `jira-worklog-v0.1.0`).
- To pin or stage a rollout, point a second marketplace at a release branch
  or tag (`"ref"` on the `github` source). Give early-access and stable groups
  different endpoint-managed settings.
- To withdraw a plugin straight away, set it to `false` in managed
  `enabledPlugins`.
