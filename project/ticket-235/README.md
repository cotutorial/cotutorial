# Ticket 235: Optimize idle CPU with mtime-gated planfile intake, auto-pruning, and subcommand --json

- **ID**: ticket-235
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-21

## Session execution authorization

`SESSION_EXECUTION_AUTHORIZATION`: Recorded from explicit user continuation instruction on 2026-12-21 following 7-hour overnight live audit of `cotutorial-queue-loop.service`.

## Goal and scope

Eliminate idle CPU overhead observed during 7-hour continuous operation of `cotutorial-queue-loop.service` by gating Planfile CLI subprocess spawns on `.planfile/` mtime fingerprints (with periodic force-refresh fallback), adding optional automatic completed-task pruning + WAL checkpointing inside `ContinuousQueueRunner`, and accepting `--json` both before and after every `queue_cli` subcommand.

Allowed implementation scope:
- `src/cotutorial/queue_engine.py`
- `src/cotutorial/queue_cli.py`
- `tests/test_queue_engine.py`

## Acceptance criteria

- [x] AC-01: `ContinuousQueueRunner.run_intake()` skips unchanged Planfile projects via cheap `.planfile/` mtime fingerprinting until `planfile_force_refresh_seconds` elapses or files change.
- [x] AC-02: `ContinuousQueueRunner` supports periodic automatic `prune_completed()` + WAL checkpointing via `prune_interval_seconds`.
- [x] AC-03: `cotutorial.queue_cli` accepts `--json` both before and after any subcommand (e.g., `drain --json` and `--json drain`).
- [x] AC-04: Unit tests verify mtime-gated skipping, change detection, automatic periodic pruning, and post-subcommand `--json`; `./project/governance-check.sh` passes.
