# Ticket 107: Make uritime-uribus a required cotutorial dependency

- **ID**: ticket-107
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Promote the pinned `uritime-uribus` backend from the optional `query` extra to
the base dependency set, matching the removal of the frozen fallback.

## Acceptance criteria

- [x] AC-01: `pyproject.toml` pins `uritime-uribus` in `project.dependencies`.
- [x] AC-02: The optional `query` extra is removed; docs say the backend is required.
- [x] AC-03: Governance passes; the cotutorial OneDev profile installs the pinned backend for tests.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
