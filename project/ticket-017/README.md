# Ticket 017: Add cotutorial TellMesh Lockerless OQLLM zero-token Twinerd guided workflow

- **ID**: ticket-017
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Authorization**: SESSION_EXECUTION_AUTHORIZATION (requested by human owner)
- **Created**: 2026-12-08

## Goal and scope

Add a first-class Co-Tutorial template (`tellmesh-lockerless-oqllm-twinerd`) and CLI command (`cotutorial twinerd zero-token-connect`) that orchestrates the end-to-end PersonAuth SSO flow across TellMesh -> Lockerless -> OQLLM -> Twinerd (`linux-711b` / `twinerd/<dev>/agy`) so `OQLLM_TELLMESH_CLI_TOKEN` is minted by TellMesh, sealed directly into Lockerless via URL hash ingest, and leased on demand by `oqllm` without manual token copy/paste or plaintext storage.

## Acceptance criteria

- [ ] AC-01: `secret_relay.py` exposes `build_tellmesh_zero_token_connect_plan(...)` with read-only Lockerless/OQLLM vault readiness probes and non-secret `!` URLs (`save_to=lockerless`).
- [ ] AC-02: `builtin-templates.json` includes `tellmesh-lockerless-oqllm-twinerd` with PersonAuth, Twinerd, TellMesh->Lockerless human click boundary, Lockerless entry probe, and OQLLM readiness steps.
- [ ] AC-03: `cli.py` adds `cotutorial twinerd zero-token-connect [--check] [--json]` cleanly without printing or saving raw tokens.
- [ ] AC-04: `tests/test_tellmesh_lockerless_oqllm_flow.py` passes alongside existing `cotutorial` pytest suites and `./project/governance-check.sh`.
