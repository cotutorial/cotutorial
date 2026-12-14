# Ticket 150: Support per-step mixed-executor dispatch for executor auto in runner

- **ID**: ticket-150
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Fixes #152 (`PLF-008`): support per-step mixed-executor dispatch for `--executor auto` inside `cotutorial.runner.run_tutorial` (`shell`, `twinerd`, `surface`, and fail-closed `human_gate`) and preserve `executor="auto"` pass-through from `cotutorial.cli` without pre-collapsing heterogeneous tutorials into a single executor.

## Acceptance criteria

- [x] AC-01: `runner.run_tutorial(..., executor="auto")` routes and dispatches each mutating step per `task_router.route_tutorial`, stopping at `human_gate` steps (`awaiting_human`, `human_gate_required=True`).
- [x] AC-02: `cli.main` passes `executor="auto"` to `run_tutorial` for `run` and `registry run`.
- [x] AC-03: Regression tests in `tests/test_task_router.py` verify mixed `shell`/`surface`/`twinerd`/`human_gate` dispatch, zero unintended `bind_scoped_tab_session` calls on shell-only tutorials, and `surface_failed` parity under `executor="auto"`.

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
