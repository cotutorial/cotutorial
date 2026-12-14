# Ticket 151: Avoid duplicate DAG routing in executor auto

- **ID**: ticket-151
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Follow-up optimization to #158 (`ticket-150`): pass the pre-computed `routed_plan` from `cotutorial.cli` (`run` and `registry run`) into `cotutorial.runner.run_tutorial(..., executor="auto", routed_plan=...)`, avoiding a duplicate `task_router.route_tutorial()` pass during `--executor auto` execution, and normalize surface environment mapping via `_normalize_surface_env()` and `_build_auto_route_map()`.

## Acceptance criteria

- [x] AC-01: `runner.run_tutorial` accepts optional `routed_plan` and reuses it instead of calling `task_router.route_tutorial` a second time when `cli.py` already routed `--executor auto`.
- [x] AC-02: Verify `tests/test_task_router.py` (including `test_cli_auto_executor_routes_tutorial_only_once`), `tests/test_twinerd_guards.py`, `tests/test_surface_executor.py`, `tests/test_cotutorial.py`, `tests/test_user_registry_sync.py` (`94 passed`), `standard_pack_check.py`, and governance gates (`--actor agent` & `--actor ci`) pass with 0 errors.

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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
