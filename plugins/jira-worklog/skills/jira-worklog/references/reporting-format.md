# Reporting format

`audit_worklogs.py audit` prints the report. Show it as printed. You may add
explanation around it, but never edit its numbers.

## Sections, in order

1. **Incomplete data** banner, only when there were API errors or missing pages.
2. One line: employee, total hours, number of worklogs, timezone.
3. **Days:** `| Date | Day | Hours | Status |`. Status is MISSING, BELOW TARGET,
   MET, ABOVE TARGET, HOLIDAY, LEAVE or WEEKEND.
4. **Findings:** `| ID | Date | Issue | Problem | Action |`, one row per
   finding, or "No issues found." Suggested worklogs appear here as
   "Suggested worklog: <time> · <description>". They fill only the gap on
   missing and below-target days, use only tickets whose start/end dates
   cover the day (falling back to the employee's catch-all
   ticket), and start in the Jira profile timezone. Start times of existing
   worklogs are not checked.

## After the report

Do not repeat each finding. Ask the employee to reply per ID, for example
"F1 valid, F2 log 3h on PROJ-12 'Fixed login'".

## Status wording

Use these exact terms. Never use a stronger term than the result supports.

| Term | Meaning |
|---|---|
| Audit completed | Stage A finished; say "with incomplete data" if the banner is shown |
| Corrections proposed | Number of findings in the plan |
| Awaiting approval | No decision recorded yet |
| Corrections applied | Write call returned without error (not yet verified) |
| Corrections verified | `verify` returned `VERIFIED` |
| Corrections failed | `FAILED`, `VERIFICATION FAILED` or `ABORTED` |

Rejected, confirmed-valid and not-applied items are listed separately, each
with its reason.
