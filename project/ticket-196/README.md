# Ticket 196: feat(ask): use COTUTORIAL_REPO_REGISTRY for CLI ask when no registry flag

- **ID**: ticket-196
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Use `COTUTORIAL_REPO_REGISTRY` as the default catalog source for `cotutorial ask`
when no explicit catalog is supplied, failing closed on invalid registry files
and preserving legacy behavior when the variable is unset.

## Acceptance criteria

- [ ] AC-01: CLI `ask` without `--registry` uses `COTUTORIAL_REPO_REGISTRY` and routes through the catalog.
- [ ] AC-02: An invalid environment registry yields blocked `invalid_repo_registry` and exit code 2.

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
