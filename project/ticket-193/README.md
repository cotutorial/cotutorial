# Ticket 193: Compare the ApiFit adapters with their baselines in a clean install

- **ID**: ticket-193
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

PLF-020, cotutorial/cotutorial#179. Result: `docs/ANALYSIS/APIFIT_ROLLOUT.md`.

SESSION_EXECUTION_AUTHORIZATION: User asked to continue the rollout tasks.

## Acceptance criteria

- [x] AC-01: Both variants answer identical prompts in separate clean installs, with at least 30 rounds after warm-up.
- [x] AC-02: The new adapters start no process, device event or foreign connection, and no key reaches a log.
- [x] AC-03: The report gives versions, p50/p95, calls, refusals, accuracy, the reason for each p95 rise above 10 percent, and the rollback.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 50 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
