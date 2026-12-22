# Ticket 249: Handle cancelled executor results in ContinuousQueueRunner

- **ID**: ticket-249
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Addresses `cotutorial/cotutorial#320`. Add `cancelled` result handling and counter
accounting in `ContinuousQueueRunner` (`src/cotutorial/queue_engine.py`) so
executors returning `TaskExecutionResult(status="cancelled", ...)` persist as
terminal `cancelled` rather than falling into `quarantined`.

## Acceptance criteria

- [x] AC-01: `ContinuousQueueRunner` initializes `"cancelled": 0` in counters and persists `result.status == "cancelled"` via `store.complete_task(..., status="cancelled", ...)` with preserved `error_class` and cooldown dedupe behavior.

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
