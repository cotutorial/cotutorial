# Ticket 021: Rust Levenshtein/negation/slot kernel, System One decide gate, and constrained OQLLM generation

- **ID**: ticket-021
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Implement Etap 3 hybrid algorithmic + OQLLM decision architecture in `cotutorial`:
1. Extend `crates/cotutorial-kernel/src/lib.rs` with bounded Levenshtein typo tolerance (`<= 2`), PL/EN negation detection (`detect_negation_str`), and deterministic non-secret slot extraction (`extract_slots_tsv`), exported via additive ABI v1 FFI helpers in `src/cotutorial/__init__.py`.
2. Add `src/cotutorial/decision.py` implementing System One `POST /v1/decide` (`NUL-019`) with deterministic local fallback (`NUL-022`), cross-question Policy-DSL constraint enforcement (`NUL-020`), and static secret-boundary promotion (`enforce_secret_boundaries`, `CONF-11`).
3. Upgrade `src/cotutorial/oqllm_bridge.py` with `HTTP-Referer` / `X-OpenRouter-Title` cost attribution (`NUL-018`), `json_schema` strict generation with `json_object` fallback, `enforce_secret_boundaries` gate, and `delegated_chat_completion` (`/v1/delegated/chat`).
4. Add `cotutorial decide` subcommand and enrich `cotutorial ask` in `src/cotutorial/cli.py`.

## Acceptance criteria

- [x] AC-01: Rust kernel handles typos (`Levenshtein <= 2`), PL/EN negation detection, and slot extraction without exposing raw secrets.
- [x] AC-02: `decide_action_uri` enforces `POLICY-NOUL-NEGATION-BLOCKS-EXECUTION` and `POLICY-AUTONOMY-*-GATE` (`NUL-020`) across both `/v1/decide` and offline scorer.
- [x] AC-03: `enforce_secret_boundaries` demotes `secret.put` and human 2FA steps to human boundaries before `evaluate_urirun_acceptance`.
- [x] AC-04: Rust `cargo test`, isolated venv `pytest -q`, miniconda `python3 -m pytest -q`, `./project/governance-check.sh`, and `wellman check` pass.
