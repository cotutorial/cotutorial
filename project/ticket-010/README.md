# Ticket 010: Add OQL v6 to cotutorial bridge, oql_scenario_store probe and live Twinerd VM workflow

- **ID**: ticket-010
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Add `src/cotutorial/oql_bridge.py` to compile OQL v6 hardware scenarios (including `CALIBRATE_PRESSURE`, `PRESSURE`, `IF_DELTA_IN`, and operator `PROMPT` boundaries) into validated `cotutorial.tutorial/v1` DAGs with deterministic PL/EN human descriptions and optional OQLLM enrichment. Add the `oql_scenario_store` read probe to `src/cotutorial/runner.py`, the `from-oql` subcommand to `src/cotutorial/cli.py`, the `maskservice-oql-live-vm-test` built-in template, and `tests/test_oql_bridge.py`.

## Acceptance criteria

- [x] AC-01: `oql_bridge.oql_to_tutorial` compiles OQL v6 `PROMPT`, `TASK`, and `TEST_STEP` blocks (`CALIBRATE_PRESSURE`, `PRESSURE`, `IF_DELTA_IN`) into human/machine DAG steps with PL/EN descriptions and OQLLM fallback.
- [x] AC-02: `runner.execute_read_probe` supports `oql_scenario_store`, `cli.py` adds `from-oql`, and `builtin-templates.json` includes `maskservice-oql-live-vm-test`.
- [x] AC-03: All `pytest` unit tests (`15 passed`), `./project/governance-check.sh`, and `wellman check` pass.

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
