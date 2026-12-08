# Ticket 014: Fix ephemeral Chrome profile cleanup in portal_sync CDP runner

- **ID**: ticket-014
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Fix `execute_browser_scenario_cdp` ephemeral Chrome profile cleanup so spawned Chromium child processes exit via process group termination (`start_new_session=True` + `os.killpg`) and `TemporaryDirectory(ignore_cleanup_errors=True)` + `shutil.rmtree(..., ignore_errors=True)` never raise `Errno 39 Directory not empty`.

## Acceptance criteria

- [x] AC-01: Update `src/cotutorial/portal_sync.py` process-group teardown and non-fatal temporary profile cleanup.
- [x] AC-02: Add unit regression test in `tests/test_portal_sync_and_runs.py` verifying non-empty temporary profile teardown succeeds without `OSError`.
- [x] AC-03: Verify `pytest`, `./project/governance-check.sh --base origin/main`, and `wellman check` pass.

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
