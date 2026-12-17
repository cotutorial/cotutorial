# Ticket 204: Diagnostic flow acceptance

- **ID**: ticket-204
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

PLF-032, cotutorial/cotutorial#192.

SESSION_EXECUTION_AUTHORIZATION: User asked for the listed tasks to be done one after another.

## Acceptance criteria

- [x] AC-01: Seven signals, at least 30 measured runs each, go through the code of the seven repositories before and after the plan, with doubles for GitHub, Docker and the model.
- [x] AC-02: The report gives p50 and p95, wrong choices, duplicates, losses, time to confirmation and the share of correct refusals.
- [x] AC-03: An audit hook finds no unintended process, connection or write, and each gap found has its own follow-up task.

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
| Estimated effort | 53 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
