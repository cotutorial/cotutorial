# Ticket 146: Add cotutorial route CLI command and CLI --executor auto adaptive selection

- **ID**: ticket-146
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Wire adaptive environment- and privilege-aware routing directly into the Co-Tutorial CLI while staying strictly disjoint from active `ticket-140` (`src/cotutorial/runner.py`):

- `src/cotutorial/task_router.py`: add `resolve_router_env` and `select_tutorial_executor`.
- `src/cotutorial/cli.py`: add `cotutorial route <target> [--env ...] [--tab-url ...] [--novnc-url ...] [--no-twinerd-tui] [--json]` and add `"auto"` to `--executor` on `cotutorial run` and `cotutorial registry run`.
- `tests/test_task_router.py`: test `resolve_router_env`, `select_tutorial_executor`, `cotutorial route` (both `twinerd-tui` delegated and `--no-twinerd-tui` stdlib fallback), and `cotutorial run --executor auto --dry-run`.
- Note: fine-grained per-step mixed-executor switching inside `src/cotutorial/runner.py` is tracked separately in `.planfile` until `ticket-140` merges.

## Acceptance criteria

- [x] AC-01: `cotutorial route <target> --json` returns per-step routing decisions, `recommended_executor`, and `human_gate_steps` with optional `twinerd-tui` delegation + stdlib fallback.
- [x] AC-02: `cotutorial run` and `cotutorial registry run` accept `--executor auto` and resolve the effective executor deterministically without touching `src/cotutorial/runner.py`.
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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
