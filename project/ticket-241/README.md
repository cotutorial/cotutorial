# Ticket 241: Triage quarantined queue tasks and default Planfile intake to active sprint

- **ID**: ticket-241
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-21

## Goal and scope

Implement `cotutorial/cotutorial#309` (`PLF-36528`):

- Default `ingest_planfile_cli`, `ContinuousQueueRunner`, and `queue_cli` / `queue_autonomous` Planfile intake to the active sprint (`--sprint active`) and exclude `backlog` candidates so non-runnable backlog entries are not repeatedly ingested and quarantined.
- Classify `unsupported_executor` under `NON_RUNNABLE_STATUSES` in `queue_autonomous.py` for immediate attempt-1 quarantine under `target_not_runnable`.
- Add deterministic quarantine classification (`classify_quarantined_task`) and reversible triage/backup tooling (`triage_quarantined_tasks` and `triage-quarantine` CLI subcommand) while keeping real shell and infrastructure errors quarantined.

## Acceptance criteria

- [x] AC-01: Default Planfile intake uses `--sprint active` and excludes `backlog` items unless `--sprint all` or `backlog` is explicitly requested.
- [x] AC-02: `unsupported_executor` quarantines cleanly on attempt 1 and `triage-quarantine` writes JSON backups before reclassifying or retiring `koru_non_runnable` entries.
- [x] AC-03: Focused pytest suites, `./project/governance-check.sh --no-cache`, and `wellman check` pass.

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
| Estimated effort | 60 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
