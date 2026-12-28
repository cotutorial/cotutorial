# Ticket 267: Atlas r6.38 N01 full local CoTutorial acceptance and GOV-WORK-START-001 readback

- **ID**: ticket-267
- **Owner**: agent:antigravity (requested by human owner in session)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-28
- **Authorization**: `SESSION_EXECUTION_AUTHORIZATION` — explicit user selection of Atlas r6.38 N01 (`cotutorial/cotutorial @ c32bf85` full local acceptance + `GOV-WORK-START-001` readback without modifying foreign branches).

## Goal and scope

Execute full local acceptance of `cotutorial/cotutorial @ c32bf854229e8bc610b6b52b18d7d715d5d26704` (post PR `#341`–`#344`) inside this isolated governed worktree, and record the forensic read-only readback of `GOV-WORK-START-001` (`refs/heads/ticket/224-subactor-chat-evidence`) and `GOV-PACKAGING-003` (untracked `cotutorial.zip` in primary checkout).

Deliverables strictly inside `allowedPaths`:
- `docs/ANALYSIS/ATLAS_R638_N01_COTUTORIAL_ACCEPTANCE.md`
- `docs/ANALYSIS/atlas-r638-n01-cotutorial-acceptance.report.json`

Explicitly out of scope / preserved untouched:
- `refs/heads/ticket/224-subactor-chat-evidence` (foreign local branch already squash-merged as `22b33a3` / PR `#285`)
- `cotutorial.zip` in primary checkout
- `docs/README.md` (excluded to remain 100% disjoint from `ticket-224`)
- Docker execution, live MCP connections, production activation (`HOLD`)

## Acceptance criteria

- [x] AC-01: Disjoint ticket scope allocated through `./project/new-ticket.sh` (`work_start_check.py` `blockers: []`).
- [ ] AC-02: Rust kernel built and `cargo test --locked` passed inside this worktree (`libcotutorial_kernel.so` SHA-256 recorded).
- [ ] AC-03: Full `pytest` suite (`tests/`, 108 files) executed through governed `wellman run --root <WT>` with exact counts recorded.
- [ ] AC-04: Targeted N01 checks verified (`verify_native_artifacts()`, CLI version + 32 subcommands, `detect_negation()` 8/8, Stage 3 43 tests / 32 templates, live Python -> Node v20.19.5 exchange, `wellman check`).
- [ ] AC-05: Forensic readback of `GOV-WORK-START-001`, `GOV-PACKAGING-003`, and Docker boundary recorded with `0` foreign mutations.
- [ ] AC-06: `./project/governance-check.sh` and `wellman check` pass with `0` errors; PR opened for independent Validator review.
