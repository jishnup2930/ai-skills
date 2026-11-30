# Automatic and suspicious worklog detection

Implemented in `detectors.classify_auto_log`. Every flagged worklog lists its
evidence. A finding means "please confirm", never "this is wrong".

## HIGH CONFIDENCE

Any one of the following is strong evidence:

- The `author` or `updateAuthor` (account ID or display name, case-insensitive)
  is listed in `automation_accounts`.
- The comment contains one of the `automation_markers` (a case-insensitive
  substring match).
- The worklog has a property key listed in `automation_property_keys`.
  Request worklog properties with `expand: "properties"` for this check.

## POSSIBLE

Indirect evidence only. The finding always adds the note "timing alone does
not prove automation".

- **Late creation:** `created` is more than `late_creation_threshold_hours`
  (48h by default) after the work ended (`started` + duration).
- **Outside working hours:** `created` falls outside `working_hours` (09:00–19:00
  by default) or on a weekend.
- **Burst creation:** at least `batch_creation.min_entries` worklogs (3) were
  created within `batch_creation.window_seconds` (60s) of each other. Bulk
  tools behave this way, though so does a person catching up on a week.

## NORMAL

None of the above applies. Nothing is reported.

## Handling in Stage B

Ask the employee whether the entry is valid:

- **Valid:** record `operation: "none"`. Nothing is written.
- **Wrong values:** collect the correct values and record an `update`.
- **Should not exist:** the Jira MCP integration cannot delete worklogs, so
  the employee deletes the entry in Jira. Record the decision as `rejected`
  and add a note.

## Tuning

Organisations add their own integration accounts and markers through the
configuration overrides described in `audit-rules.md`, without changing any
code. Start conservatively. Keep the late-creation threshold generous, because
many people log their time at the end of the week.
