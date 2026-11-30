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

## Not used: timing

Jira does not record how a worklog was entered, so a late, after-hours or
bulk entry looks the same whether a person or a tool made it. Timing is
therefore never used; it only flagged people who log their week on Monday.
A tool that logs under the employee's own account with no marker or
property cannot be detected.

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
code. 