# Ticket 280: Atlas r6.44 P01 full governed pytest, post-PR356 Compose B3 BigInt parity, and 3-URN contract audit on 4eb6fdb

- **ID**: ticket-280
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

Read-only Atlas r6.44 `P01` qualification on exact `cotutorial/cotutorial`
`origin/main` commit `4eb6fdb6bf364b70eedf5cc3fe669abf1cd1b06c` (post-PR `#356`):
- Build & test `crates/cotutorial-kernel` in-tree.
- Run isolated offline Compose `B3` lab (`verify_compose_lab.py`, `13/13` checks including `unsafeInputBigInt` > 2^53).
- Run deterministic `cotutorial.closure_cli run-b5` (`12/12` matched).
- Run read-only in-memory audit of `Tutorial.from_dict` / `plan_hash` / `validate_dag` for `process_uri` + 3 versioned URNs + `runtimeRef` and `uriprocess.json`.
- Run full governed `pytest` suite via `wellman run --allow-primary-venv -- pytest -q`.

Zero source/test modifications; `new_canonical_ids_created: 0`, `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`, `live_models_b5: NOT_RUN`.

## Acceptance criteria

- [x] AC-01: `crates/cotutorial-kernel` builds and passes `cargo test --locked` (`9 passed; 0 failed`, SHA-256 `49240031db71cb1a23ad2e839abbe1128bd83c483ac5f551a87359d06e2be37d`).
- [x] AC-02: Post-PR `#356` Compose `B3` lab passes with `verdict: "MATCH"` and `13/13` checks `true` (`unsafeInputBigIntMatch: true`, `22527005336107228493`).
- [x] AC-03: `closure_cli run-b5` passes `12/12` deterministic cases and 3-URN / `runtimeRef` contract audit records exact `TutorialStep` behavior (top-level 5/5 dropped, `human_input`/`actions` preserved, cycles rejected).
- [x] AC-04: Full governed `pytest` suite passes cleanly inside `ticket-280` (`1273 passed, 102 subtests passed in 230.32s`, `GOV-PASS`).
- [ ] AC-05: Governed docs deliverables pass `wellman check` and `governance-check.sh`, and independent Validator approves and merges `ticket-280`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
