# Ticket 252: Reconcile awaiting_human Planfile tasks against all sprint fast caches

- **ID**: ticket-252
- **Planfile**: PLF-36530
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Live `queues-live.sqlite3` retains `awaiting_human` tasks under `planfile:*` queues even after their corresponding Planfile tickets settle (`done`/`closed`/`cancelled`) externally. Two gaps cause this:

1. `read_planfile_ticket_status()` only inspects `.planfile/sprints/current.yaml.fast.json`, returning `None` once a ticket is archived to `history-*.yaml.fast.json` or `backlog.yaml.fast.json`.
2. `cotutorial.queue_autonomous` has no reconciliation path to retire already-settled `awaiting_human` Planfile tasks back to `cancelled` (`externally_settled`).

This ticket extends `read_planfile_ticket_status()` to search `current.yaml.fast.json`, then newest-first `history-*.fast.json`, then other `*.fast.json` sprint caches, adds `reconcile_settled_planfile_tasks()` + the `reconcile-settled` CLI subcommand, and hooks periodic reconciliation into `queue_autonomous run` when Planfile intake is enabled.

## Acceptance criteria

- [x] AC-01: `read_planfile_ticket_status()` prefers `current.yaml.fast.json`, falls back to newest `history-*.fast.json`, then other `*.fast.json` files, and ignores corrupt JSON caches.
- [x] AC-02: `reconcile_settled_planfile_tasks()` supports dry-run and `--apply` transitions of settled `planfile:*` `awaiting_human` tasks to `cancelled` (`externally_settled`) while leaving `open`, `blocked`, and non-`planfile:*` tasks untouched.
- [x] AC-03: CLI `python -m cotutorial.queue_autonomous reconcile-settled` exposes `--queue`, `--planfile-project`, `--workspace-root`, `--apply`, and `--json`, and `run` performs periodic reconciliation when Planfile intake is active.
- [x] AC-04: Focused unit tests pass in `tests/test_queue_autonomous.py` and governance checks pass.
