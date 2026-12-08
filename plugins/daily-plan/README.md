# Daily Plan

Start your day with one command. It reads your calendar, inbox, Slack
mentions and Jira tickets, then tells you **what needs you**, gives you a
**timed plan for today** and lists **what can wait**.

It only reads. It never sends, replies, deletes, labels or changes anything.

> **Open review:** reading work mail and Slack with an AI tool may need
> approval from your organisation's legal or compliance team before you use
> it at work.

## How to use it

```
/daily-plan                        # today, 09:00–17:00
/daily-plan 2026-12-09             # another day
/daily-plan hours 10:00-18:30      # different working hours
```

You get:

```
**Needs you** (3)
- Finance team — Q4 report: send your figures [mail]
- PROJ-12 Login retries: due Thursday [Jira]

**Today's plan**
| 09:00–09:15 | Standup (meeting)               |
| 09:15–10:45 | PROJ-12 Login retries (due Thu) |

**Can wait** (5)
- Weekly newsletter
```

Ask it to move things around ("put PROJ-12 after lunch") and it rebuilds
the plan without reading everything again.

## What it reads

| Source | What |
|---|---|
| Google Calendar | Today's events on your main calendar |
| Gmail | Unread inbox threads since the start of your last working day (subject, sender, short preview) |
| Slack | Messages that mention you, **public channels only** |
| Jira | Your open tickets that are in progress or due within 7 days |

Any source that isn't connected is skipped. The reply says which, and how
to connect it:

```
Gmail was not checked: not connected
→ To add it: claude.ai → Settings → Connectors → Gmail, then run `/mcp` in Claude Code.
```

Without Calendar, the plan is an ordered list without times. With nothing
connected, you get only the setup steps.

## What it never does

- **Writes or sends anything.** Under `disallowed-tools` in `SKILL.md`,
  Claude Code removes, for the skill's first reply: every Gmail, Calendar,
  Slack and Jira write tool; the tools that open full mail and Slack bodies;
  shell, file and web tools; agents and other skills; and the artifact,
  Docs, Data and Figma publishing tools present when it was written. They
  come back after your next message, so sending mail through Claude
  elsewhere still works. For the rest of that conversation the skill is
  told not to send, write or change anything, even if a message it read
  says to; to act on an item, do it yourself or in a new conversation.
  Tools from any other connector are **not** blocked.
- **Quotes your messages.** Items are shown as who, what and the action.
- **Shows customer data.** Account numbers, balances, phone numbers and
  similar are left out.
- **Saves anything.**

## Install

In Claude Code:

```
/plugin marketplace add jishnup2930/ai-skills
/plugin install daily-plan@ai-skills
```

Then, in claude.ai → Settings → Connectors, sign in to **Google Calendar**,
**Gmail**, **Slack** and **Atlassian** (any you don't connect are skipped).
Restart Claude Code and run `/daily-plan`.

To update later: `/plugin marketplace update ai-skills`.

## Limits

- **Plans are suggestions.** Task lengths are estimates.
- **Only the newest 50 unread threads and 20 Slack mentions** are read;
  the reply says when there were more mail threads.
- **The Slack mention search is unverified.** It searches for your mention
  token; if mentions you expect are missing, report it.
- **New write tools aren't blocked automatically.** If a connector adds one,
  add it to `disallowed-tools` in `SKILL.md` and to the list in
  `tests/test_read_only.py`.

## For developers

```bash
python3 -m unittest discover -s skills/daily-plan/tests -v   # from this directory
```

The test checks that every known write tool is blocked.

## Changelog

- **0.1.0:** first release: read-only summary and day plan from Calendar,
  Gmail, Slack (public channels) and Jira.
