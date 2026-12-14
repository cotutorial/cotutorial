# Ticket 139: Register TUI/GUI/VUI surface discovery and execution procedures in dockuri.json

- **ID**: ticket-139
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Register `proc://cotutorial/surfaces/discover/v1` and `proc://cotutorial/surfaces/run/v1` in `dockuri.json` (`wellmanifest.dockuri/v1`) under workstream `integration` so DockURI procedure indexing and ecosystem status reflect the multi-environment TUI, GUI, and VUI surface operations.

## Acceptance criteria

- [x] AC-01: Scope is bound cleanly to `dockuri.json` under workstream `integration`.
- [x] AC-02: `cotutorial ecosystem procedures --json` indexes both `proc://cotutorial/surfaces/discover/v1` and `proc://cotutorial/surfaces/run/v1`.
- [x] AC-03: Full pytest suite and `./project/governance-check.sh` pass (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 40/100 |
| Complexity | M |
| Estimated effort | 40 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
