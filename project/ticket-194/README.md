# Ticket 194: feat(registry): discover read-only operations from repo poa_registry manifests

- **ID**: ticket-194
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Discover read-only operations from repository-local `poa_registry.py`
`OPERATIONS` literals for any scanned repo, use Hostguard's manifest instead of
the hardcoded fallback, and retain built-in fallbacks when no manifest exists.

## Acceptance criteria

- [ ] AC-01: A repo `poa_registry.py` manifest contributes operations and service-prefixed labels to a valid sealed catalog.
- [ ] AC-02: Hostguard's manifest overrides the built-in fallback while repos without one keep built-ins.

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
