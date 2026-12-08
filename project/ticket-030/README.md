# Ticket 030: Resolve and run user registry tutorials directly from cotutorial CLI or URL

- **ID**: ticket-030
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

Resolve private and shared user registry tutorials seamlessly inside `cotutorial plan/verify/run` by ID or URL (`?tab=registry&template=<id>`, `/v1/user/tutorials/<id>`, `/v1/plans/<id>`), and add `cotutorial registry list|run|save` subcommands.

## Acceptance criteria

- [x] AC-01: `runner.py` (`plan_tutorial`, `verify_tutorial`, `run_tutorial`) resolves `/v1/user/tutorials/<id>` with PersonAuth Bearer credentials.
- [x] AC-02: `cotutorial registry list|run|save` prints ready `!cotutorial run <id>` and `curl` launch commands.
- [x] AC-03: `tests/test_user_registry_sync.py` and `./project/governance-check.sh` pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
