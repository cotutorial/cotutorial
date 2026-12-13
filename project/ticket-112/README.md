# Ticket 112: feat(cotutorial): emit HiL actor timeline, deployed status, and TellMesh decision links

- **ID**: ticket-112
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Add `src/cotutorial/hil_runtime.py`, custody propagation in `src/cotutorial/uribus_compat.py`, `request_id`/`mode` deep-link support in `src/cotutorial/auth.py:build_tellmesh_permission_url`, and per-actor HiL timeline emission (`awaiting_human` -> `approved` -> `deployed` -> `verified`) in `src/cotutorial/uribus_runtime.py`.

## Acceptance criteria

- [x] AC-01: `build_tellmesh_permission_url` / `create_tellmesh_decision_request` emit `?request=dec_<16hex>&mode=approve_and_execute` deep links without regressing legacy `pregrant_uri`.
- [x] AC-02: `execute_approved_hil_decision` and `execute_tutorial_uribus` verify `tmrcpt1.` + `plan_hash`, reject self-approval/failures fail-closed, and emit chronological per-actor UriBus events with `hil_timeline`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 60 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
