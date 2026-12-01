# Stage B: confirm and correct

Read this when the employee replies to the audit plan. `${CLAUDE_SKILL_DIR}`
is the skill's base directory and `$WORKDIR` is the audit's working directory.

Collect a decision for each finding, one at a time. For each one:

- **Auto-log or duplicate**: ask whether the entry is valid. If it is,
  record the operation as `none`. If not, ask what the correct values are. If
  the entry should not exist, explain that deletion is not supported through
  this integration and must be done in Jira by hand.
- **Entry or day above 7 hours**: list every relevant worklog and ask for the
  correct duration of each.
- **Order for a missing or below-target day:** go through its suggested
  worklogs first. Then ask about the `MISSING_DAY` or `BELOW_TARGET` item only
  for time the accepted suggestions do not cover; if they cover the gap,
  record it as `none`.
- **Suggested worklog** (`SUGGESTED_ENTRY`, missing or below-target days): show only
  the date, issue, time and description, then ask "Log this? (yes / edit /
  skip)". Wait for the answer; never log a suggestion without an explicit yes.
  On yes, use `operation: "create"` with `new_values` copied exactly from the
  proposal's `suggested_values`. On edit, use the employee's values. On skip,
  record `rejected`. Time and description can be edited, but the issue and
  date cannot; for a different ticket use the `MISSING_DAY` item. Do not
  mention where a suggestion came from unless asked.
- **Missing or below-target day**: ask for the actual work date (inside the
  audit period), the Jira issue key, the duration and a work description.
  Create nothing until the employee has supplied all four. You can create at
  most one new worklog per finding in each run.
- **One change per worklog per run.** If a worklog needs a second edit,
  re-run the audit afterwards.
- Tell the employee that changing logged time also changes the issue's
  remaining estimate in Jira.
- **Before writing anything**, show the existing value, the proposed value and
  the reason. Ask "Apply this exact change? (yes/no)". Record the employee's
  words in `employee_confirmation`.

Write the decisions to `$WORKDIR/approvals.json`, using the `session_id` from
`plan.json`:
```json
{"session_id": "<from plan.json>",
 "corrections": [{"proposal_id": "F2", "decision": "approved",
   "operation": "update", "issue_key": "PROJ-456", "worklog_id": "10001",
   "new_values": {"duration_seconds": 21600},
   "employee_confirmation": "Yes, change it to 6h"}]}
```
`decision` must be `approved` or `rejected`. `operation` must be `update`,
`create` or `none`. `new_values` can contain only `duration_seconds`,
`started` (ISO 8601 with an offset) and `comment`. Every value must come
from the employee, or be a suggested value the employee explicitly accepted.

Then:

1. Re-fetch each affected issue's worklogs the same way as in Stage A, and
   save them to `$WORKDIR/fresh.json`, using the same `user` block.
2. Run `python3 ${CLAUDE_SKILL_DIR}/scripts/validate_corrections.py precheck --plan $WORKDIR/plan.json --approvals $WORKDIR/approvals.json --fresh $WORKDIR/fresh.json > $WORKDIR/ops.json`.
   Report every item under `not_applied` together with its reason. If a record
   has changed since the audit, show the new values and start that item again.
3. Before each item in `operations`, restate the change in one line. Then call
   `executeWrite` with the `tool` it names, passing `inputs` plus `cloudId`
   exactly as given. Make one call per item and never batch them.
4. Re-fetch the affected issues into `$WORKDIR/after.json`. Then run
   `python3 ${CLAUDE_SKILL_DIR}/scripts/validate_corrections.py verify --operations $WORKDIR/ops.json --fresh $WORKDIR/after.json [--created F5=<new worklog id> ...]`.
5. Report each item as **VERIFIED**, **VERIFICATION FAILED**, **FAILED**,
   **REJECTED**, **NOT APPLIED**, **ABORTED** or **AWAITING APPROVAL**. Never
   call an item a success unless `verify` returned `VERIFIED`.
6. Delete `$WORKDIR`.

If `precheck` says writes are disabled, tell the employee that corrections are
switched off by their organisation. Employees cannot turn them on themselves.
Then give them the approved changes as a
list they can make in Jira themselves.
