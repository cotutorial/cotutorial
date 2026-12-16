# Ticket 168: Isolate global resume fixtures under project-bound pytest scratch

- **ID**: ticket-168
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-16

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under oqllm PLF-014, discovered during PLF-013. Repair global resume tests running inside the Wellman execution directory. Publish through independent review. No runtime or deployment changes.

## Acceptance criteria

- [x] AC-01: Exercise global and local lookup while keeping all writes inside pytest scratch. Confirm the full test suite on the enrolled runtime.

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
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
