# Ticket 354: Do not count failed machine steps as ready in run reports

- **ID**: ticket-354
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-02

## Goal and scope

PLF-26074, cotutorial/cotutorial#420. SESSION_EXECUTION_AUTHORIZATION
comes from the owner's instruction to work the Planfile backlog.
Limit this change to machine readiness in the result reducer and its tests.
The separate registry import fix belongs to ticket-353.

## Acceptance criteria

- [x] AC-01: A failed machine step is absent from the ready list.
- [x] AC-02: Keep independent pending work available and dependent steps blocked.
- [x] AC-03: Render the failure and allow recovery on an updated result.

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

## Verification

Both failure cases reproduced on the old reducer. The nine regression cases cover failed and independent work, a later success, actor defaults and human waiting. The isolated suite passed 1798 tests and 138 subtests. Ticket 353 handles registry import separately.
