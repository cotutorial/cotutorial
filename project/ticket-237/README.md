# Ticket 237: Add koru status outcome normalizer for waiting_input and target_not_runnable

- **ID**: ticket-237
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-21

## Session execution authorization

`SESSION_EXECUTION_AUTHORIZATION`: Recorded from explicit user continuation instruction on 2026-12-21 following 7h40m continuous fleet audit of `cotutorial-queue-loop.service`.

## Goal and scope

Add a modular outcome normalizer and CLI wrapper (`src/cotutorial/queue_autonomous.py`) around `cotutorial.queue_dispatchers` so `koru queue: status=waiting_input` / `human_required` outcomes are parked as `awaiting_human` (preserving active deduplication across Planfile refreshes instead of re-enqueueing 6× as `done`) and `koru queue: status=target_not_runnable` / `no_runnable_tickets` outcomes are immediately quarantined without burning 3 retries.

Allowed implementation scope:
- `src/cotutorial/queue_autonomous.py`
- `tests/test_queue_autonomous.py`

## Acceptance criteria

- [x] AC-01: `parse_koru_queue_status` extracts `koru queue: status=<state>` reliably from stdout/stderr.
- [x] AC-02: `normalize_koru_result` maps `waiting_input`/`human_required` to `awaiting_human` (`human_boundary`) and `target_not_runnable`/`no_runnable_tickets` to immediate `quarantined` (`target_not_runnable`).
- [x] AC-03: `make_normalized_autonomous_executor` wraps `make_autonomous_executor` cleanly and prevents re-enqueueing parked `waiting_input` Planfile tickets on subsequent ingests.
- [x] AC-04: Unit tests and `./project/governance-check.sh` pass.
