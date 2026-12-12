# Ticket 105: Pin the uribus query backend to an exact release

- **ID**: ticket-105
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Replace the unresolved `uritime-uribus>=0.1` extra with the exact merged
revision, document the pin and verify a fresh install.

## Acceptance criteria

- [x] AC-01: `pyproject.toml` pins `uritime-uribus` to `151d9be2073329a3ed44e758b58e55360234abab`.
- [x] AC-02: `docs/query.md` documents the pin and the direct install command.
- [x] AC-03: A fresh venv installs from the pin and runs `cotutorial query` without `COTUTORIAL_URIBUS_SRC`.
- [x] AC-04: The shared path reports `SHARED_COMPONENTS=True` and `SHARED_BUILDER=True`; governance passes.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
