# Ticket 118: Add CLI cotutorial runs --revalidate and --apply support

- **ID**: ticket-118
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Add `patch_portal_run` and `revalidate_portal_runs` to `src/cotutorial/portal_sync.py` and expose `--revalidate` / `--apply` on `cotutorial runs` in `src/cotutorial/cli.py` to detect duplicate scenarios and resolved PRs fail-closed.

## Acceptance criteria

- [x] AC-01: `cotutorial runs --revalidate [--apply]` detects duplicates (`superseded`) and PR-closed runs without pending TellMesh links (`resolved`), failing closed when GitHub state is unavailable.
- [x] AC-02: `pytest` and `./project/governance-check.sh` pass cleanly.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
