# Ticket 236: Add autonomous koru and willman planfile dispatchers module

- **ID**: ticket-236
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-21

## Session execution authorization

`SESSION_EXECUTION_AUTHORIZATION`: Recorded from explicit user instruction on 2026-12-21 requesting continuous, hands-free multi-hour execution of backlog and future tasks using `cotutorial`, `subactor`, `willman`, and `koru`.

## Goal and scope

Add a modular, self-contained autonomous Planfile ticket dispatcher (`src/cotutorial/queue_dispatchers.py`) so `cotutorial`'s continuous multi-queue runner can route unbound `planfile_ticket` tasks autonomously to `koru --queue --project <repo> --ticket <id>` or `willman --hub <url> submit --enqueue-only` (with safe fallback to `awaiting_human` when neither target is available).

Allowed implementation scope:
- `src/cotutorial/queue_dispatchers.py`
- `tests/test_queue_dispatchers.py`

## Acceptance criteria

- [x] AC-01: `dispatch_to_koru` invokes `koru --queue --project <repo_path> --ticket <ticket_id> --actor <actor> --format json` with bounded timeout and structured receipts.
- [x] AC-02: `dispatch_to_willman` submits unbound tickets to `willman-hub` via `willman --hub <url> submit --enqueue-only` with transient-error classification.
- [x] AC-03: `make_autonomous_executor(mode="auto")` prefers `koru` when `repo_path` + `koru` are available, falls back to `willman`, and parks safely in `awaiting_human` otherwise, while passing non-ticket tasks to `default_task_executor`.
- [x] AC-04: Standalone CLI (`python -m cotutorial.queue_dispatchers run|drain`) and unit tests pass alongside `./project/governance-check.sh`.
