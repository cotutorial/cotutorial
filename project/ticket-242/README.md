# Ticket 242: Filter non-runnable Planfile executors before queue ingestion

- **ID**: ticket-242
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Implement `cotutorial/cotutorial#311`:

- Filter non-runnable Planfile items before queue ingestion in `src/cotutorial/queue_engine.py` (`ingest_planfile_payload` and `ingest_planfile_cli`): skip `NON_RUNNABLE_EXECUTORS` (`human`, `bot`, `operator`, `manual`), `NON_RUNNABLE_LABELS` (`needs-human`, `human-only`, `manual-only`, `operator-only`), `[OPERATOR]` title prefixes, and non-runnable item statuses (`blocked`, `awaiting_human`, `paused`, `cancelled`, `done`, `closed`) by default, with an opt-in `include_non_runnable: bool = False` flag and `skipped_non_runnable` accounting.
- Add focused unit tests in `tests/test_queue_engine.py` covering non-runnable filtering, runnable defaults (`llm`, `auto`, omitted executor), and `include_non_runnable=True`.

## Acceptance criteria

- [x] AC-01: Non-runnable executors (`human`, `bot`, `operator`, `manual`), labels (`needs-human`, `human-only`, `manual-only`, `operator-only`), `[OPERATOR]` titles, and non-runnable statuses are skipped by default in `ingest_planfile_payload` / `ingest_planfile_cli` and counted in `skipped_non_runnable`.
- [x] AC-02: Runnable items (`executor` in `llm`, `auto`, or omitted) remain ingested normally, and `include_non_runnable=True` restores opt-in ingestion.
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
