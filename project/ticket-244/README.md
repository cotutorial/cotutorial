# Ticket 244: Wire cotutorial queue subcommand into CLI with live DB resolution

- **ID**: ticket-244
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Implement `PLF-36524`: wire the `cotutorial queue` subcommand (`enqueue`, `ingest-planfile`, `ingest-inbox`, `status`, `list`, `drain`, `run`, `requeue`, `recover`, `prune`, `schema`) directly into `src/cotutorial/cli.py` via shared helpers in `src/cotutorial/queue_cli.py`, add default live DB resolution (`queues-live.sqlite3` when present and `queues.sqlite3` is absent), and add unit tests in `tests/test_queue_cli.py`.

## Acceptance criteria

- [x] AC-01: `cotutorial queue` exposes all `queue_cli` subcommands (`enqueue`, `ingest-planfile`, `ingest-inbox`, `status`, `list`, `drain`, `run`, `requeue`, `recover`, `prune`, `schema`) with `--db` and `--json` accepted before and after the queue subcommand.
- [x] AC-02: `resolve_queue_db_path()` preserves explicit `--db` and `COTUTORIAL_QUEUE_DB` overrides while preferring existing `.subactor/recovery/cotutorial/queues-live.sqlite3` when `queues.sqlite3` does not exist.
- [x] AC-03: Unit tests in `tests/test_queue_cli.py` and existing queue/CLI test suites pass locally alongside `./project/governance-check.sh`.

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
