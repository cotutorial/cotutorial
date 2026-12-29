# Ticket 314: preserve-dockuri-description-in-repo-registry-labels

- **ID**: ticket-314
- **Owner**: agent:gemini
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

Preserve standard DockURI `"description"` fields in `operationLabels` inside
`_discover_dockuri_manifest_v1_operations` and `_discover_dockuri_operations`
when `"desc"` (and `"title"` for v1 root processes) is absent, fixing the
dropped description bug across all 18 `src/dockuri.json` operations in
`semcod/bottlenecks`, `semcod/diagit`, and `subactor/reflex`.

## Acceptance criteria

- [x] AC-01: Operations declaring `"description"` retain it in `operationLabels`, `"desc"` keeps precedence when both are present, and `ruff`, `pytest`, and `./project/governance-check.sh` pass cleanly.

## Authority boundary

- `authority`: `advisory_only`
- `execution_allowed`: `false`
- `production_gate`: `HOLD`
