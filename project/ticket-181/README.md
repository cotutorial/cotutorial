# Ticket 181: Report unexecuted steps and probe timeouts honestly in the runner

- **ID**: ticket-181
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Fix #98, #97 and the first part of #74. The default executor only plans a
mutating step, yet recorded it as passed, so a run ended as completed while
nothing had changed.

SESSION_EXECUTION_AUTHORIZATION: User asked to take the older CoTutorial bugs in order.

## Acceptance criteria

- [x] AC-01: An authorized mutating step the standard executor did not run is awaiting_human, its dependants do not start and the run is not completed (#98).
- [x] AC-02: A probe that exceeds its budget reports the time, the redacted command and partial output; a missing command still reports did not run (#97).
- [x] AC-03: verify accepts --allow-shell-probes and still runs no mutating step (first part of #74).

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
