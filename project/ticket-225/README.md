# Ticket 225: Align scoped CDP input with the declared chat action

- **ID**: ticket-225
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION — the user requested continued testing of
Heyasa routing through CoTutorial and Twinerd. The native browser experiment
classified CDP input as a human step while the URI worker typed into the form.
An action nested in the payload could also replace the requested operation.
Keep the fix within the scoped-tab decoder and its tests.

## Acceptance criteria

- [x] AC-01: Interpret the two browser CDP input URI spellings as a scoped
      fill for an ordinary text field. Retain the read-only step boundary.
- [x] AC-02: Reject mixed actions and malformed or sensitive input before any
      action, without copying typed values to failures.
- [x] AC-03: Verify the native router and isolated Twinerd browser delivery.

## Verification

The local suite passed 727 tests. Loading the five candidate source sets
in a single process passed 938 tests. With the local ticket-221 router,
the scoped executor delivered one input and one click on a fresh Twinerd
desktop. The Heyasa status panel opened. A missing selector, a sensitive
field and a conflicting operation each produced zero input and click events.

The separate UriBus runtime still suggested a fallback for a missing field
and attempted the dependent click. The Heyasa queue also reported completion
while approval was pending. The scoped decoder cannot certify either result.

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
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
