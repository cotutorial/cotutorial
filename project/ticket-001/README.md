# Ticket 001: Adopt new-project governance

- **ID**: ticket-001
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-08

## Goal and scope

Adopt `wellmanifest/new-project` (`0.20.168`, `b7d2de9ad8d1e993262d99cd92d89dfede23a116`) governance scaffold and `wellmanifest/docs` pin for `cotutorial/cotutorial`.

## Acceptance criteria

- [x] AC-01: `./project/governance-check.sh --actor agent` passes cleanly (`GOV-PASS`).
- [x] AC-02: `wellman check --root .` passes with 0 errors and `worktree_guard` reports `GOV-WORKTREE-OVERLAP-PASS`.
