# Audit rules

These rules are implemented in `scripts/worklog_core.py`, `scripts/detectors.py`
and `scripts/audit_worklogs.py`. All thresholds come from configuration (see
[Configuration](#configuration)).

## Period and timezone

- **Default period:** Monday to Friday of the previous calendar week. On a
  Monday this is still the week that has just ended, not the current week.
- **Custom period:** `--start YYYY-MM-DD --end YYYY-MM-DD`. Both dates are
  needed and both are inclusive.
- **Timezone:** `Asia/Kolkata` by default. An employee can override it with
  `--timezone` or their own config file.
- **Grouping:** worklogs are always grouped by the `started` timestamp,
  converted to the employee's timezone. They are never grouped by `created`.

## Data collection

1. Identify the employee with `atlassianUserInfo`. Without an `accountId` the
   audit stops, because it cannot be restricted to the employee's own data.
2. Find issues with
   `worklogAuthor = currentUser() AND worklogDate >= <start-1> AND worklogDate <= <end+1>`.
   The extra day on each side allows for the user's Jira profile timezone.
   The exact range is applied afterwards in Python.
3. For each issue, call `listJiraIssueWorklogs` with `startedAfter` and
   `startedBefore` set to the padded window, and fetch every page.
4. That operation returns **every author's** worklogs on the issue. Only the
   employee's own worklogs (`author.accountId` equal to the employee's
   `accountId`) are kept. The rest are counted but never shown.
5. A worklog ID that appears twice is counted once and produces a warning.
   Failed calls go in `errors`. If fewer worklogs arrive than the page `total`,
   that is recorded as a warning. Either way the report opens with an
   **Incomplete data** banner.

Fields collected for each worklog: ID, issue key, issue summary, author,
started, created, updated, duration in seconds, comment (ADF is flattened to
text), update author and property keys.

## Validations

| Check | Rule | Finding |
|---|---|---|
| Missing weekday | Mon–Fri, not a holiday or leave day, no worklogs | `MISSING_DAY` |
| Below target | 0 < daily total < target | `BELOW_TARGET` |
| Above target | daily total > target (exactly the target counts as met) | `ABOVE_TARGET` |
| Long entry | one worklog > `individual_limit_seconds` (exactly the limit is fine) | `ENTRY_ABOVE_LIMIT` |
| Auto-log | see `auto-log-detection.md` | `AUTO_LOG` |
| Duplicate | same issue, starts ≤ 30 min apart, durations within 15 min, comment similarity ≥ 80% | `DUPLICATE` |
| Empty comment | `require_comment` is true and the comment is blank | `EMPTY_COMMENT` |
| Invalid date | starts in the future, logged more than 1h before it started, weekend, holiday or leave day | `INVALID_DATE` |
| Metadata | timestamp or duration missing or unparseable, `updated` < `created`, zero duration | `INCONSISTENT_METADATA` |

Weekends are listed in the daily breakdown but are never counted as missing.
Holidays come from configuration. The employee gives leave days for each run
with `--leave`, and half-day leave with `--half-day`. On a half day the target
is halved (3.5h); anything from half to a full day is shown as `HALF DAY`
and raises no finding.

## Configuration

`config/defaults.json` ships with the skill. Overrides are merged in this
order, with later ones winning:

1. Files listed in the `JIRA_WORKLOG_AUDITOR_CONFIG` environment variable,
   separated by `:`. This is the organisation level and can be set through
   managed settings `env`.
2. `~/.config/jira-worklog-auditor/config.json`, the employee level.
3. `--config PATH` arguments.

This lets an organisation add automation accounts, markers and holidays
without editing the skill. `writes_enabled` and `deletion_allowed` can only be
set at the organisation level; levels 2 and 3 cannot change them. An example organisation file:

```json
{
  "automation_accounts": ["<automation accountId>", "Timesheet Bot"],
  "automation_markers": ["logged via calendar sync"],
  "holidays": ["2026-12-25"]
}
```
