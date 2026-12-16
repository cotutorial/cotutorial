# Ticket 169: Isolate wheel and UrtLog integration checks from host and test order

- **ID**: ticket-169
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-16

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION under oqllm PLF-015. Publish isolated integration checks through independent review. Avoid production and dependency changes.

## Acceptance criteria

- [x] AC-01: Keep the wheel lookup inside its simulated filesystem and exercise the real five-kind UrtLog store even after earlier tests import the legacy package.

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
| Estimated effort | 47 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
