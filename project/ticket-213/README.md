# Ticket 213: Focus the bound tab and run browser checks in read steps

- **ID**: ticket-213
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

Issues #259 and #260. Browser actions in a `read` step were dropped without a word, so read-only
checks had to be marked `write`. DOM actions ran on a hidden tab, where the page itself may wait.

SESSION_EXECUTION_AUTHORIZATION: the owner asked to continue with #259 and #260 (2026-12-18).

## Acceptance criteria

- [x] AC-01: Observing actions run in a read step with `--executor twinerd --yes`; otherwise the step is `unverified` and says why.
- [x] AC-02: A mutating browser action in a read step fails the step before anything runs.
- [x] AC-03: The bound tab is brought to the front once, before the first DOM action of a step; a failure is in the step result.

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
