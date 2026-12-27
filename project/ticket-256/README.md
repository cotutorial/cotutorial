# Ticket 256: Keep the end of a failed command's output

- **ID**: ticket-256
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-27

## Goal and scope

A failed command was recorded with the first 500 characters of its output. For a Python traceback
these are the calls, and the cause in the last line was lost (#331). Record the last 500 characters.

## Acceptance criteria

- [x] AC-01: A shell task that fails with a long traceback records its last line.
- [x] AC-02: Failed Koru and Willman dispatches do the same.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
