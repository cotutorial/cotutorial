# Ticket 023: Add PersonAuth user tutorial registry sync helpers

- **ID**: ticket-023
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Add PersonAuth Bearer token loading (`_load_personauth_bearer`) and `save_user_registry_tutorial` / `list_user_registry_tutorials` helpers to `src/cotutorial/portal_sync.py` targeting `/v1/user/tutorials`, while also attaching PersonAuth credentials in `save_executed_run_to_portal` and `list_portal_executed_runs`.

## Acceptance criteria

- [x] AC-01: `save_user_registry_tutorial` and `list_user_registry_tutorials` send redacted JSON and `Authorization: Bearer` headers without logging credentials.
- [x] AC-02: `save_executed_run_to_portal` attaches PersonAuth Bearer token when configured.
- [x] AC-03: `tests/test_user_registry_sync.py` and `./project/governance-check.sh` pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
