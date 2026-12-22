# Ticket 243: Add Planfile terminal dedupe cooldown and filter coding-agent/owner-decision items

- **ID**: ticket-243
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Implement `cotutorial/cotutorial#313`:

- Add `owner-decision` to `NON_RUNNABLE_LABELS` and `NON_RUNNABLE_QUEUES = frozenset({"coding-agent"})` in `src/cotutorial/queue_engine.py` (`_is_non_runnable_planfile_item`).
- Add `dedupe_cooldown_seconds: float = 0.0` to `QueueStore.enqueue(...)` so recently completed (`done`/`cancelled`) tasks within the cooldown window deduplicate cleanly instead of causing infinite Planfile re-enqueue storms.
- Set `DEFAULT_PLANFILE_DEDUPE_COOLDOWN_SECONDS = 3600.0` in `ingest_planfile_payload` and `ingest_planfile_cli`.
- Add unit tests in `tests/test_queue_engine.py`.

## Acceptance criteria

- [x] AC-01: `owner-decision` labels and `coding-agent` queue items are filtered as non-runnable by default (and still respected under `include_non_runnable=True`).
- [x] AC-02: Planfile ingestion respects `dedupe_cooldown_seconds` (default 3600.0s) across `done`/`cancelled` rows while `dedupe_cooldown_seconds=0.0` disables cooldown.
- [x] AC-03: Focused pytest suites, `./project/governance-check.sh --no-cache` (both default and `--actor ci`), and `wellman check` pass.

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
