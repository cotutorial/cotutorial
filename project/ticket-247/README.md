# Ticket 247: Filter non-current Planfile sprints during active queue ingestion

- **ID**: ticket-247
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Fixes `cotutorial/cotutorial#318`: prevent active Planfile queue intake from ingesting secondary sprints (such as `followups-*`) that `koru` rejects as `target_not_runnable`.

## Acceptance criteria

- [x] AC-01: `ingest_planfile_payload` supports `allowed_sprints`, `ingest_planfile_cli(..., sprint="active")` restricts named sprints to `("current", "active")` while keeping omitted/empty sprints backwards compatible and `sprint="all"` unchanged.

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
