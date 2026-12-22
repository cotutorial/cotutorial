# Ticket 248: Reconcile externally claimed, settled, or blocked Planfile tickets on koru target_not_runnable

- **ID**: ticket-248
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Fixes `cotutorial/cotutorial#320`: when `koru` reports `target_not_runnable` for a ticket already transitioned externally in Planfile (`in_progress`, `done`/`cancelled`, `blocked`/`awaiting_human`), reconcile cleanly instead of falsely quarantining it.

## Acceptance criteria

- [x] AC-01: `read_planfile_ticket_status` inspects `.planfile/sprints/current.yaml.fast.json` read-only, `normalize_koru_result` reconciles externally settled/claimed/blocked tickets without fabricating `done`, and unit tests verify all transitions fail-closed.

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
