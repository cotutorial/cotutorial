# Ticket 122: Allow configurable command timeout in shell executor

- **ID**: ticket-122
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Fix the hardcoded 30s command timeout in `cotutorial.runner._execute_step_commands` (`src/cotutorial/runner.py`) by reading optional positive integer `timeout` from step actions (including when bound via `--cmd STEP_ID=COMMAND`) and exposing `run_tutorial(..., command_timeout=30)` and CLI `--command-timeout` in `src/cotutorial/cli.py`.

## Acceptance criteria

- [x] AC-01: `tests/test_shell_executor.py` passes, verifying action-level `timeout`, per-step `--cmd` binding timeout preservation, `command_timeout` override, safe fallback on invalid timeout values, and CLI `--command-timeout` parsing.
- [x] AC-02: `./project/governance-check.sh --base origin/main --head HEAD` passes (`GOV-PASS`).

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
