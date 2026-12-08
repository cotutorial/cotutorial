# Ticket 026: Fix System One decide options payload, Lockerless NL triggers, and v0.7.1 contract prep

- **ID**: ticket-026
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

1. Send `"options": ["true", "false"]` on the `execution_allowed` `noul` question in `decide_action_uri()` (and handle `"true"`/`"false"` strings + `OQLLM_DECIDE_URL`).
2. Add PL/EN NL triggers to `_BUILTIN_LOCKERLESS_CORE_OPS`, bump `CONTRACT_VERSION` and `probe_version()` fallback to `0.7.1`, add `"decide " arg` to `build_gbnf_grammar()`, and refine candidate intent ranking in `_local_score_candidates()` and `crates/cotutorial-kernel/src/lib.rs`.
3. Verify Rust tests, Python tests (venv + miniconda), `./project/governance-check.sh --actor agent`, and `wellman check --root .`.

## Acceptance criteria

- [x] AC-01: `decide_action_uri("pokaz wpisy w lockerless", use_remote=False)` selects `proc://lockerless/secrets/list` and remote payload passes `["true", "false"]` options on `execution_allowed`.
- [x] AC-02: `cargo test`, Python `pytest -q tests/`, `./project/governance-check.sh --actor agent`, and `wellman check --root .` pass cleanly.
