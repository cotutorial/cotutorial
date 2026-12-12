# Ticket 098: Document and declare the cotutorial query dependency

- **ID**: ticket-098
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Document the `cotutorial query` / `cotutorial tui` surface and declare the
optional `uritime-uribus` query backend. The implementation code is owned by
ticket-097 in the `application` workstream; this integration ticket only owns
`pyproject.toml` and `docs/query.md`.

SESSION_EXECUTION_AUTHORIZATION: The user asked to execute the
`docs/analysis/uribus-and-cotutorial-query-handoff.md` tasks on 2026-12-12 and
then said `kontynuuj` for the next tasks.

## Acceptance criteria

- [x] AC-01: `docs/query.md` documents the SQL subset, time sugar, output formats, filters, run directory override and TUI controls.
- [x] AC-02: `pyproject.toml` exposes an optional `query` extra for `uritime-uribus` without making it a hard runtime dependency.
- [x] AC-03: The documented local-development path uses `COTUTORIAL_URIBUS_SRC` and does not hardcode a host path in shipped code.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
