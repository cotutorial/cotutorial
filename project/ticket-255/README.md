# Ticket 255: Read the Koru status before the output is shortened

- **ID**: ticket-255
- **Owner**: agent:claude-code (`SESSION_EXECUTION_AUTHORIZATION`)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-27

## Goal and scope

Issue #329. The dispatcher kept the last 2000 characters of the Koru output, which lost the
status of a long ticket, so a ticket that waits for a person was recorded as `done`.

## Acceptance criteria

- [x] AC-01: The status is read from the whole output and kept in the receipt.
- [x] AC-02: A status that is quoted in the text of a ticket does not replace the real one.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
