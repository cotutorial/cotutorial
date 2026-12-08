# Ticket 024: Bump cotutorial packaging manifests to v0.7.0

- **ID**: ticket-024
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Integration packaging bump aligning `VERSION`, `pyproject.toml`, `dockuri.json`, and `uriprocess.json` with `CONTRACT_VERSION = "0.7.0"` merged in `ticket-020`, `ticket-021`, and `ticket-022`.

## Acceptance criteria

- [x] AC-01: `./project/governance-check.sh --actor agent` passes (`GOV-PASS`).
- [x] AC-02: `wellman check --root .` passes (`0` errors).
