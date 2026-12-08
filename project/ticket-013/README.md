# Ticket 013: Add portal executed-scenarios sync, browser scenario runner, and CDP/clone fixes

- **ID**: ticket-013
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Add portal executed-scenarios sync (`portal_sync.py`), stdlib CDP browser scenario executor (`execute_browser_scenario_cdp`), `cotutorial runs` / `--save-portal` CLI flags, workspace CORS + `/local/runs` + `/local/browser/scenario` routes, and fix the `execute_browser_clone_snapshot` TypeError in `uribus_runtime.py`.

## Acceptance criteria

- [x] AC-01: Implement `src/cotutorial/portal_sync.py` (`list_local_runs`, `save_executed_run_to_portal`, `list_portal_executed_runs`, `execute_browser_scenario_cdp`).
- [x] AC-02: Wire `--save-portal`, `runs` CLI subcommand, workspace `/local/runs` + CORS `OPTIONS`, and fix `uribus_runtime.py` `clone-browser` snapshot invocation.
- [x] AC-03: Verify all unit tests pass via `pytest`.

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
