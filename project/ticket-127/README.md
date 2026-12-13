# Ticket 127: Allow pending empty CDP target URL and poll until initial navigation settles

- **ID**: ticket-127
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Fix Chrome CDP target binding when a newly created target initially reports an empty `""` URL in `/json/list` during initial TLS/navigation warmup, and poll live CDP targets up to 2.0s until initial navigation settles while still failing closed on external domains.

## Acceptance criteria

- [x] AC-01: `_resolve_bound_cdp_target` accepts pending empty initial URL `""` on `preferred_target_id` while continuing to raise `TabScopeViolationError` on any non-empty host outside `bound_host`.
- [x] AC-02: `bind_scoped_tab_session` polls live CDP targets briefly until initial navigation leaves `""` / `about:blank`.

## Evidence

- `PYTHONPATH=src pytest tests/test_twinerd_tab_executor.py -q` -> `13 passed in 0.49s`.
- `PYTHONPATH=src pytest -q` -> `267 passed in 43.77s`.
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.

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
