# Ticket 201: Exit 0 when a registry/run dry-run preflight is ready

- **ID**: ticket-201
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Owner asked to test CoTutorial after activating 0.12.0 on get.cotutorial.com (PLF-020). `install.sh --run prototypowanie-content-audit --dry-run` printed a ready preflight and wrote an overallStatus=ready receipt, yet exited 1, which the installer documents as an install/precondition failure. 0.11.0 behaves the same.

## Acceptance criteria

- [x] AC-01: A ready dry run exits 0; completed 0, awaiting_human 2 and blocked 1 are unchanged; a ready real run still exits 1.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
