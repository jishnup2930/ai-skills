# Contributing a skill

Every skill must be **independently documented and tested**, and must not
change any other skill.

## 1. Before you start

- Check [plugins/README.md](plugins/README.md) for an existing skill that
  already covers the need.
- Agree an owner (a team, not one person) who will review future changes.
- If the skill touches company data or systems, identify the MCP server it
  will use. Inspect that server's real operations; never invent tool names.

## 2. Create the skill

```
plugins/<skill-name>/                    # plugin root, kebab-case
├── .claude-plugin/plugin.json           # name, version, description, author
├── README.md                            # purpose, prerequisites, usage, limitations
└── skills/
    └── <skill-name>/                    # must match `name` in SKILL.md
        ├── SKILL.md                     # YAML frontmatter + instructions
        ├── references/                  # optional: detail the skill reads on demand
        ├── scripts/                     # optional: deterministic logic
        └── tests/                       # required whenever scripts/ exists
```

`SKILL.md` frontmatter must be valid YAML. At a minimum it needs:

```yaml
---
name: <command-name>   # short; users type /<command-name>
description: <what it does and when to use it, key use case first>
---
```

Set `disable-model-invocation: true` for any skill with side effects, so it
runs only when a person invokes it. Reference bundled files with
`${CLAUDE_SKILL_DIR}`.

Do not create a `bin/` directory in a skill: claude.ai does not install
plugins that contain one.

## 3. Register it

Add an entry to `.claude-plugin/marketplace.json`:

```json
{ "name": "<skill-name>", "source": "./plugins/<skill-name>", "description": "..." }
```

The entry `name` must equal the `name` in `plugin.json`. Also add a row to
[plugins/README.md](plugins/README.md).

## 4. Engineering standards

- Python 3.11+, PEP 8, type hints, docstrings, standard library first.
- Keep side-effecting code apart from logic you can test, and inject
  adapters so that tests never touch live systems.
- **Never commit credentials, tokens or real personal data**, not even as
  realistic placeholders. Test fixtures must be synthetic.
- Write operations must need explicit human approval and must be verified
  after they run.
- UK English in documentation.
- Code that touches payment reconciliation, ledger balances or float
  management needs a mandatory human review before merge.

## 5. Check and submit

```bash
claude plugin validate .
python3 -m unittest discover -s plugins/<skill-name>/skills/<skill-name>/tests -v
```

Open a pull request that describes the skill, the systems it touches, the
permissions it needs and the test results. A CODEOWNER for the skill and one
platform maintainer must approve it.

## 6. Changing an existing skill

Bump `version` in that skill's `plugin.json` on every user-visible change.
Users keep their installed version until it changes. Note the change in the
skill's README under "Changelog".
