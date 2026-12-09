# Ticket 037: Integrate single-link zero-token URL with dockuri, taskand, paxlet and subactor bridges

- **ID**: ticket-037
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

Upgrade `cotutorial` zero-token URL generation (`secret_relay.py`, `builtin-templates.json`) to use TellMesh's 1-click `auto_connect=1&grant_pregrant=1&auto_redirect=1` link and add `ecosystem_bridge.py` + `cotutorial ecosystem` / `plan --to-taskand` connecting `cotutorial` with `dockuri`, `taskand`, `paxlet`, and `subactor`.

## Acceptance criteria

- [x] AC-01: `build_tellmesh_zero_token_connect_plan` and `tellmesh-lockerless-oqllm-twinerd` emit the single 1-click TellMesh URL (`grant_pregrant=1&auto_connect=1&pregrant_effect=read&auto_redirect=1`).
- [x] AC-02: `ecosystem_bridge.py` exposes `discover_ecosystem_status`, `list_dockuri_procedures`, and `tutorial_to_taskand_dag` wired to `cotutorial ecosystem status|procedures` and `cotutorial plan --to-taskand`.
- [x] AC-03: Unit tests (`test_ecosystem_bridge.py`, `test_tellmesh_lockerless_oqllm_flow.py`, `test_user_registry_sync.py`) and `./project/governance-check.sh` pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | L |
| Estimated effort | 63 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
