# Ticket 250: Propagate --command-timeout to execute_tutorial_uribus and reject non-positive CLI values

- **ID**: ticket-250
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-22

## Goal and scope

Fixes `cotutorial/cotutorial#308`: propagate `--command-timeout` cleanly from CLI `run` and `registry run` into `execute_tutorial_uribus` and reject non-positive `--command-timeout` values at CLI parsing time.

## Acceptance criteria

- [x] AC-01: `--command-timeout` rejects zero, negative, and non-integer inputs via `_positive_command_timeout` while keeping default `30`, and forwards `command_timeout=args.command_timeout` into both `execute_tutorial_uribus` call sites.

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
