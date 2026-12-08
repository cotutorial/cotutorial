# Ticket 028: Expose cotutorial_decide in stdio MCP, decide.route in A2A, and prepare v0.7.2

- **ID**: ticket-028
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

1. Register `decide.route` (`mcp: cotutorial_decide`, `proc://cotutorial/decide/v1`) in `COTUTORIAL_OPERATIONS`, dispatch it in `_dispatch_operation()` (`A2A`) and `handle_jsonrpc()` (`cotutorial mcp`), and bump `CONTRACT_VERSION` / `probe_version()` fallback to `0.7.2`.
2. Add MCP & A2A `decide.route` parity tests.

## Acceptance criteria

- [x] AC-01: `cotutorial mcp` lists `cotutorial_decide` and returns `proc://lockerless/secrets/list` for `"pokaz wpisy w lockerless"` (and blocks negations with `POLICY-NOUL-NEGATION-BLOCKS-EXECUTION`).
- [x] AC-02: `cargo test`, isolated venv `pytest`, miniconda `pytest`, `./project/governance-check.sh --actor agent`, and `wellman check --root .` pass cleanly.
