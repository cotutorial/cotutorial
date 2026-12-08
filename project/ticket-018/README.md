# Ticket 018: Fix OQL parser bridge, urtlog mirror fallback, and wheel version probe

- **ID**: ticket-018
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Fix three runtime defects observed in live E2E checks of `cotutorial` `v0.6.0`:
1. `src/cotutorial/oql_bridge.py`: preserve domain-specific OQL v6 commands (`CALIBRATE_PRESSURE`, `PRESSURE`, `IF_DELTA_IN`) when `oqlos.core.oql_parser` is installed in the Python environment.
2. `src/cotutorial/urirun_gate.py`: provide CLI (`urtlog --state <dir> append-dsl`) and companion JSONL spool (`cotutorial-uribus-spool.jsonl`) fallbacks in `mirror_records_to_urtlog()` when the `urtlog` Python package is absent in standalone wheel venvs, without corrupting `events.jsonl` hash chains.
3. `src/cotutorial/models.py`: resolve `installed_version` before defaulting `source_version` in `probe_version()`, eliminating the stale `"0.2.0"` fallback outside git checkouts.

## Acceptance criteria

- [x] AC-01: `parse_oql_blocks()` retains all OQL domain commands under both `oqlos.core.oql_parser` and standalone fallback mode.
- [x] AC-02: `mirror_records_to_urtlog()` supports `python_store`, `urtlog_cli_bridge`, and deduplicated `cotutorial-uribus-spool.jsonl` fallback without touching `events.jsonl`.
- [x] AC-03: `probe_version()` uses `installed_version` (or `"0.6.0"`) instead of `"0.2.0"` when `VERSION` is absent.
- [x] AC-04: All unit tests pass in both the isolated wheel venv and miniconda `python3`, `cargo test` passes, and governance/`wellman check` pass.
