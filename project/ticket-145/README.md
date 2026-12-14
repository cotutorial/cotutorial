# Ticket 145: Add multi-environment task/step router bridge delegating to twinerd-tui

- **ID**: ticket-145
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Add `src/cotutorial/task_router.py` (`route_tutorial_step`, `route_tutorial`) delegating step & workflow routing to `twinerd_tui.task_router` when the optional `tui` extra is installed, with a deterministic pure-stdlib fallback when `twinerd-tui` is absent. Maps selected ecosystem adapters to `cotutorial` executors (`twinerd`, `surface`, `shell`, `nlp2cmd`, `human_gate`) and enforces fail-closed human gates on CAPTCHA/2FA/secret boundaries.

## Acceptance criteria

- [x] AC-01: `route_tutorial_step` and `route_tutorial` work cleanly both when `twinerd_tui.task_router` is importable and when it is absent (stdlib fallback).
- [x] AC-02: CAPTCHA, Turnstile, 2FA/OTP, `actor == "human"`, and unprivileged root steps fail closed to `executor == "human_gate"`, while secret-bearing portal forms isolate to `cotutorial_scoped_tab` (`executor == "twinerd"`).
- [x] AC-03: `tests/test_task_router.py` and `./project/governance-check.sh --actor agent --base origin/main --head HEAD` pass cleanly.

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
