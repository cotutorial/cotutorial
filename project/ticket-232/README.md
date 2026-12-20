# Ticket 232: Continuous unbounded multi-queue ticket and task engine

- **ID**: ticket-232
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Session execution authorization

`SESSION_EXECUTION_AUTHORIZATION`: Recorded from explicit user instruction on 2026-12-20 requesting conversion of continuous multi-queue guidelines into `cotutorial`, auditing queue continuity, and iteratively fixing until `cotutorial` can sustain an unbounded number of ticket and live/ad-hoc task queues without interruption.

## Goal and scope

Implement a durable, fault-isolated, continuous multi-queue execution engine in `cotutorial` capable of sustaining an unbounded number of named queues (Planfile ticket queues + live/ad-hoc tasks created on the fly) with fair round-robin scheduling, crash-safe lease reclamation, bounded-memory continuous execution, and cotutorial control schema generation.

Allowed implementation scope:
- `src/cotutorial/queue_engine.py`
- `src/cotutorial/queue_cli.py`
- `src/cotutorial/watcher.py`
- `tests/test_queue_engine.py`

## Acceptance criteria

- [x] AC-01: SQLite WAL-backed `QueueStore` supports an unbounded number of dynamically created named queues with idempotent deduplication, fair round-robin claiming (no head-of-line blocking), and crash-safe expired-lease reclamation.
- [x] AC-02: `ContinuousQueueRunner` executes tasks continuously (`max_cycles=0`) with O(1) memory, isolating schema/data/communication errors via exponential backoff retries, quarantine, and non-blocking `awaiting_human` parking.
- [x] AC-03: Live intake supports concurrent programmatic enqueue, drop-in JSON/JSONL inbox ingestion (isolating malformed lines), and Planfile executable-queue JSON ingestion.
- [x] AC-04: `watcher.run_watch_loop` supports unbounded continuous polling (`max_ticks=0`) with bounded memory retention and stop-event control while remaining backward compatible.
- [x] AC-05: Comprehensive unit, fault-injection, concurrency, and high-scale multi-queue stress tests pass alongside `./project/governance-check.sh`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
