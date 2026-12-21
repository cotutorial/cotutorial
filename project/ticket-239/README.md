# Ticket 239: fix(uribus): propagate command_timeout into uribus_runtime shell execution

- **ID**: ticket-239
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-21

## Goal and scope

To be completed from human-owned input.

## Acceptance criteria

- [ ] AC-01: Scope is approved by a human owner.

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

## Summary (ticket-239 / PLF-36526)

- Propagates `command_timeout` in `execute_tutorial_uribus` to both `_execute_step_commands` and `dispatch_uri_action` (with `command_timeout` fallback before the 15s default in `shell`/`proc` URI execution).
- Adds `--command-timeout` to `cotutorial.uribus_runtime` CLI parser (`main()`).
- Follow-up in `src/cotutorial/cli.py` (lines 1174 and 2177) remains deferred while foreign `ticket-201` (`agent:claude`) holds `src/cotutorial/cli.py`.
