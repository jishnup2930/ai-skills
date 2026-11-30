# Correction rules

Implemented in `scripts/validate_corrections.py`.

## Read and write separation

| Read (Stage A and pre/post checks) | Write (Stage B only) |
|---|---|
| `atlassianUserInfo`, `searchJiraIssuesUsingJql`, `listJiraIssueWorklogs` | `addOrEditJiraIssueWorklog` |

Python never calls Jira. Claude makes the MCP calls, and the scripts decide
which writes are allowed and whether each one worked.

## Master switch

`writes_enabled` is **false** in `config/defaults.json`. While it is false,
`precheck` refuses every write and the employee gets a manual to-do list
instead. An administrator turns writes on through an organisation override
once the audit engine has been piloted.

`writes_enabled` and `deletion_allowed` are **organisation-only**. They are
read only from the defaults and from the files in `JIRA_WORKLOG_AUDITOR_CONFIG`.
If an employee file or `--config` sets them, the value is ignored and a
warning is logged.

## What an approval must contain

Each approval is checked individually:

- `session_id` matches the plan from this audit run. Approvals from another
  run are refused as a whole.
- `proposal_id` is a finding from that plan.
- `decision` is `approved`, and `employee_confirmation` holds the employee's
  own words.
- `operation` is `update`, `create` or `none`. `delete` is always refused
  because the integration does not support it. `deletion_allowed` exists only
  for a future adapter.
- **update:** `worklog_id` belongs to that finding, and `issue_key` matches the
  snapshot.
- **create:** allowed only for a `MISSING_DAY`, `BELOW_TARGET` or
  `SUGGESTED_ENTRY` finding. A `SUGGESTED_ENTRY` create must keep the
  suggested issue and date; its time and description may be edited.
  `issue_key`, `duration_seconds`, `started` and `comment` must all be
  present, and nothing is filled in by default. `started` must fall inside the
  audit period and not in the future. At most one create is allowed per
  finding.
- **One write per worklog per run.** If two approvals target the same
  worklog, only the first is applied.
- The re-fetched data must carry the same `accountId` that the audit ran for.
  The plan records it.
- Durations are whole minutes from 1m to 24h. `started` is ISO 8601 with an
  offset. The comment is not blank. The issue key matches `ABC-123`.

## Before each write

1. Re-fetch the worklog.
2. Compare `started`, `duration_seconds`, `comment` and `updated` with the
   audit snapshot (timestamps as instants, in the audit's timezone). If any
   differ, abort that item (`ABORTED`).
3. If the worklog is no longer the employee's, or no longer exists, abort.

## The write

- Use `addOrEditJiraIssueWorklog`. Pass `worklogId` to edit; leave it out to
  create.
- The duration is sent as `timeSpent` (for example `6h 30m`) and `started` as
  `yyyy-MM-ddTHH:mm:ss.000+hhmm`.
- Editing a worklog only changes the fields you pass, and it keeps the
  original author. A new worklog is always logged as the calling user.
- Jira lowers the issue's remaining estimate by the time logged. Tell the
  employee about this side effect.
- Make one call per approved item. Bulk writes are never allowed.

## After each write

Re-fetch the worklog and compare it with the approved values. Duration must
match exactly, `started` to the minute, and the comment after whitespace is
normalised. Fields that were not part of the approval must be unchanged. A
created worklog must have been created after the precheck, allowing 5
minutes for clock differences. Any mismatch gives `VERIFICATION FAILED`, and the change must not
be reported as successful.
