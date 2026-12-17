# Ticket 197: Recognize a direct prohibition of a read request

- **ID**: ticket-197
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Found while measuring PLF-020: "Do not list tutorial runs" was planned as the
read `proc://cotutorial/runs/list`. Nothing ran, because a preview never executes.

SESSION_EXECUTION_AUTHORIZATION: User asked to continue the rollout tasks.

## Acceptance criteria

- [x] AC-01: An English or Polish prohibition directly before a read verb is a negation and gives no plan.
- [x] AC-02: A missing privilege, a failed read or a statement about a person is still not a negation, and the kernel and its Python fallback agree.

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
| Estimated effort | 58 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
