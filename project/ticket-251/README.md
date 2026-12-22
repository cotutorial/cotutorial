# Ticket 251: Skip operator and deferred Planfile queues during active ingestion

- **ID**: ticket-251
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Skip `operator` and `deferred` Planfile queues plus `deferred` labels during active Planfile queue ingestion (`src/cotutorial/queue_engine.py`) so non-autonomous human/deferred backlog items do not enter `queues-live.sqlite3` or inflate `awaiting_human`.

## Acceptance criteria

- [x] AC-01: `NON_RUNNABLE_LABELS` includes `"deferred"`, `NON_RUNNABLE_QUEUES` includes `"operator"` and `"deferred"`, and unit tests verify only runnable `default` queue items are enqueued.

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
