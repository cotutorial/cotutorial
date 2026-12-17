# Ticket 198: feat(decide): use COTUTORIAL_REPO_REGISTRY when no catalog is supplied

- **ID**: ticket-198
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Make `decide_action_uri` use `COTUTORIAL_REPO_REGISTRY` when no explicit
catalog is supplied, failing closed on invalid registry files and preserving
behavior when the variable is unset.

## Acceptance criteria

- [ ] AC-01: CLI decide without `--registry` uses `COTUTORIAL_REPO_REGISTRY` for read previews.
- [ ] AC-02: Invalid environment registry returns blocked `invalid_repo_registry` with exit code 2.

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
