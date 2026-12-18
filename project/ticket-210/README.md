# Ticket 210: Name the URTLog release for the Monag drift timer in the rollout plan

- **ID**: ticket-210
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

Correct step 3a of `docs/ANALYSIS/DIAGNOSTIC_ROLLOUT.md`: the primary Monag venv
already has `--record`, but bundles URTLog 0.4.0, so the timer must load the deployed URTLog release b19d32d.

SESSION_EXECUTION_AUTHORIZATION: the owner asked to continue the rollout work (2026-12-18); documentation only, no deployment.

## Acceptance criteria

- [x] AC-01: Step 3a names the Monag executable and the URTLog release it must use.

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
| Estimated effort | 52 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
