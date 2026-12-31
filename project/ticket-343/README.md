# Ticket 343: Never answer a read request with a mutating operation

- **ID**: ticket-343
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

Six tests in `tests/test_algorithmic_decision.py` fail when the current Lockerless
contract lies next to this repository. Offline, "List project owners" proposed
`proc://lockerless/projects/members/remove`: the shared noun was enough to nominate
an operation. The contract grew by project operations and made this visible.

## Acceptance criteria

- [x] AC-01: A request that opens with a read verb never proposes a mutating operation offline.
- [x] AC-02: Read operations and explicit mutating requests are still found.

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
