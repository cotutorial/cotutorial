# Ticket 020: Federate SSOT nl-api contract, A2A handler, generated MCP/GBNF, and Lockerless bridge

- **ID**: ticket-020
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Implement Etap 2 SSOT contract federation in `cotutorial`:
1. Add `src/cotutorial/contracts.py` (`wellmanifest/nl-api-llm` & `nl-dsl-llm`) unifying `COTUTORIAL_OPERATIONS` and federated `lockerless.api.json` operations with `CONF-11` secret-plane classification (`classify_secret_plane_policy`).
2. Generate `nl-api` registry, `MCP_TOOLS` (`NUL-015`), A2A Agent Card (`protocolVersion: "0.3.0"`) & JSON-RPC `message/send` dispatcher (`handle_a2a_jsonrpc`), dynamic GBNF grammar, and strict `cotutorial.tutorial/v1` JSON Schema from that single contract (`CONF-04`).
3. Upgrade `src/cotutorial/auth.py` (`list_lockerless_metadata` + `call_lockerless_operation`) to integrate `lockerless-py` with `/api/v1/secrets` REST fix and `CONF-11` UriBus guard.
4. Expose `catalog --format a2a|mcp|json-schema|federated` in `src/cotutorial/cli.py`.

## Acceptance criteria

- [x] AC-01: Single SSOT contract in `src/cotutorial/contracts.py` generates `nl-api`, `MCP_TOOLS`, A2A card/dispatcher, GBNF, and strict JSON Schema.
- [x] AC-02: Lockerless contract ops are annotated with `CONF-11` policies and `secret.put`/`share.open` fail closed on `via="uribus"`.
- [x] AC-03: `list_lockerless_metadata()` supports `lockerless-py`, `lockerless` CLI, and `/api/v1/secrets` REST fallback.
- [x] AC-04: All tests pass in isolated wheel venv and miniconda Python, `cargo test` passes, and governance/`wellman check` pass.
