# Jira Worklog Auditor

Checks **your own** Jira timesheet for a week, tells you what's wrong, suggests
what to log for short days, and fixes things in Jira **only after you say yes
to each change**.

It never shows or changes anyone else's worklogs, and it only ever writes
worklogs: never ticket fields, comments or statuses. The plugin enforces this
with a hook: while it's installed, Claude can't make any other write through
the Jira connector's general write tool.

> **Open review:** using Slack activity and local work sessions as evidence
> may need approval from your organisation's legal or compliance team before
> you use it at work. An organisation can switch Slack off with
> `"slack_evidence": false`.

## How to use it

```
/jira-worklog                      # last Monday to Friday
/jira-worklog for last week
/jira-worklog 2026-11-16 2026-11-20
```

It asks whether any day was leave or a half day, and whether to use Slack.
On a half day, anything from 3.5h to 7h is fine. Then you get a
short report:

```
| Date       | Day | Hours | Status       |
| 2026-11-27 | Fri | 4.00h | BELOW TARGET |

| ID | Date       | Issue   | Problem                                   | Action                          |
| F2 | 2026-11-27 | —       | 4.00h logged of 7.00h                     | Log the missing time, or ...    |
| F3 | 2026-11-27 | PROJ-12 | Suggested worklog: 3.00h · Login retries  | Log this? (yes / edit / skip)   |
```

Reply per ID, for example `F3 yes, F2 none`. Nothing is written
until you answer "Apply this exact change? (yes/no)" for that item.

## What it checks

- **Missing days** (no time logged) and **short days** (under 7h). Leave and
  holidays are skipped.
- **Too much time:** one entry over 7h, or a day over 7h. Exactly 7h is fine.
- **Auto-logs:** only with real evidence: a bot or integration account, an
  automation marker in the comment, or a property a tool set. Entering time
  late (e.g. on Monday) is never flagged.
- **Duplicates, empty descriptions, wrong dates** (weekend, future, leave day).

Start times of your existing worklogs are **not** checked.

## How it suggests what to log

For a missing or short day, it fills **only the gap** (time already logged
counts) with a time and a description per ticket:

1. **Your work sessions** on a git branch named after a ticket (e.g.
   `PROJ-12-login-retries`). The description is your commit messages, or the ticket
   summary if there are none.
2. **Tickets that were "In Progress" or "In Development"** that day, if
   they're dated for that day or you actually touched them that week (your
   own worklog, a Slack mention or a session). An open ticket by itself is
   not enough.
3. **Your catch-all ticket** (if you set `catch_all_jql`), when no ticket
   above fits and its dates cover the day.

A ticket whose Target start, Target end or Due date falls outside the day is
never used. Suggested start times are in **your Jira profile timezone**, so they show correctly in Jira. Session time on a ticket you
already logged that day isn't counted again, and nothing is suggested that
would end in the future.

Approved new entries can never push a day past the daily target, so a
suggestion and the "missing time" item can't both fill the same gap.

Suggestions are a starting point: check the hours and edit the description
before you say yes.

## Slack (optional)

If you say yes, it looks at **your own messages in public channels** and adds
a hint to short days, for example `Slack: 3 messages, 12:30–13:31`. Only
message times and ticket keys are kept. Message text is never saved, quoted
or used as a description. Private channels and DMs are never searched.

## Turning on writes

Writes are **off by default**. The audit and suggestions work without them;
you just get a list of approved changes to enter in Jira by hand.

**For everyone (admin):** set `"writes_enabled": true` in an organisation
config file listed in `JIRA_WORKLOG_AUDITOR_CONFIG`. The employee config file
(`~/.config/jira-worklog-auditor/config.json`) can't turn writes on, but
anyone can point `JIRA_WORKLOG_AUDITOR_CONFIG` at their own file, so this is
a team agreement, not a lock. To truly enforce it, set that variable through
Claude Code managed settings controlled by IT.

**For a personal pilot:**

1. Create `~/.config/jira-worklog-org.json` containing `{ "writes_enabled": true }`.
2. In `~/.claude/settings.json`, add
   `"env": { "JIRA_WORKLOG_AUDITOR_CONFIG": "/home/<you>/.config/jira-worklog-org.json" }`.
3. Optional: also deny the dedicated Atlassian write tools (`editJiraIssue`,
   `createJiraIssue`, `transitionJiraIssue`, `addOrEditJiraIssueComment`,
   `executeDestructive`, Confluence create/update) under `permissions.deny`.
   The plugin's hook already limits the general `executeWrite` tool to
   worklogs.
4. Restart Claude Code.

Each write then goes: your yes → re-check the worklog hasn't changed → write →
re-fetch and report **VERIFIED** or **FAILED**.

## Install

In Claude Code:

```
/plugin marketplace add jishnup2930/ai-skills
/plugin install jira-worklog@ai-skills
```

Restart Claude Code, then run `/jira-worklog`. To update later:
`/plugin marketplace update ai-skills`.

## What you need

- **Atlassian connector** signed in as you (claude.ai → Settings → Connectors).
- **Slack connector** (optional).
- **Python 3.11+** as `python3`. No extra packages.

## Settings

Defaults are in [config/defaults.json](skills/jira-worklog/config/defaults.json).

| Setting | Default | Meaning |
|---|---|---|
| `timezone` | `Asia/Kolkata` | Your local day for grouping worklogs |
| `daily_target_seconds` | 25200 (7h) | Daily target |
| `individual_limit_seconds` | 25200 (7h) | Largest single entry before it's flagged |
| `in_progress_statuses` | In Progress, In Development | Statuses that count as "working on it" |
| `ticket_date_fields` | start: Target start; end: Due date, Target end | Ticket date fields, by display name. Their IDs are looked up on your Jira site at each run |
| `catch_all_jql` | empty (off) | JQL that finds your catch-all ticket, e.g. `assignee = currentUser() AND summary ~ "Support"` |
| `slack_evidence` | true | Organisation can switch Slack off |
| `writes_enabled` | **false** | Organisation switch for writing to Jira |

Override per organisation (`JIRA_WORKLOG_AUDITOR_CONFIG`), per employee
(`~/.config/jira-worklog-auditor/config.json`), or per run (`--timezone`,
`--leave`, `--half-day`, `--config`).

## Limits

- **No deleting.** The Jira connector can't delete worklogs. The skill tells
  you which one to delete in Jira yourself.
- **Suggested hours are estimates.** Session time isn't the same as hours
  worked.
- **The catch-all ticket is site-specific.** Set `catch_all_jql` in your
  own config file. Date field IDs are found automatically by name.
- **Holidays must be configured.** There's no built-in holiday calendar.
- **Changing logged time also changes the ticket's remaining estimate**
  (normal Jira behaviour).
- **Claude makes the Jira and Slack calls.** The Python scripts only check
  and calculate, so results depend on Claude following `SKILL.md`.

## For developers

```bash
python3 -m unittest discover -s skills/jira-worklog/tests -v   # from this directory
```

Tests use made-up data and a fake Jira; they never contact Jira.

| File | What it does |
|---|---|
| `references/stage-b-corrections.md` | Write steps, loaded only when you approve a change |
| `scripts/audit_worklogs.py` | Runs the audit, builds the report and the correction plan |
| `scripts/detectors.py` | The checks, Slack hints and suggestions |
| `scripts/local_sessions.py` | Reads local session times and branch names (never conversation text) and your commit messages |
| `scripts/validate_corrections.py` | Checks approvals, re-checks before writing, verifies after |
| `scripts/worklog_core.py` | Config, data loading, dates and durations |
| `hooks/worklog_write_guard.py` | Plugin hook: lets `executeWrite` through only for `addOrEditJiraIssueWorklog` |

## Changelog

- **0.11.0:** fewer tokens per run: Jira calls return only the fields the
  scripts use, the field lookup reads one ticket, the timezone comes from one
  small profile call, and the write steps load only when you approve a change.
- **0.10.0:** run it as just `/jira-worklog`; auto-logs are flagged only on factual evidence; late, after-hours
  and bulk entry are no longer flagged.
- **0.9.0:** half-day leave: the day's target is halved, and 3.5h–7h
  counts as fine.
- **0.8.0:** ticket date fields are set by name (Target start, Target end)
  and their IDs are looked up on your Jira site at each run, so no field
  IDs are stored or need to be shared.
- **0.7.0:** worklog-only write guard ships with the plugin and blocks writes if it can't run;
  approved new entries can't push a day past the target; no double-counting of session
  time on already-logged tickets; suggestions never cross into another local
  day or end in the future; tested on Python 3.11 and 3.14.
- **0.6.0:** fills short days as well as missing ones; checks ticket dates;
  catch-all ticket fallback; start times in the Jira profile timezone;
  open tickets need real activity or dates; shorter report; start-time check
  removed.
- **0.5.0:** suggested time and description for missing days; Slack hints
  (public channels, times and keys only).
- **0.3.0:** security review fixes (organisation-only write switch, one write
  per worklog per run, re-checks bound to the audited user).
- **0.1.0:** first release: read-only audit, writes behind `writes_enabled`.
