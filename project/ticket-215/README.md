# Ticket 215: Discover read operations from Python registries that reference constants

- **ID**: ticket-215
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

PLF-052: extend dynamic operation discovery to Python registry repositories. The reader accepted only
plain literals, so `"effects": READ_ONLY` or `**_SELECTORS` made it skip a whole registry. Seven
repositories with a `poa_registry.py` were missing from the catalog.

`src/cotutorial/diagnostic_catalog.py` joined the scope after allocation: with more services, the
eight choices ApiFit allows must follow the query.

SESSION_EXECUTION_AUTHORIZATION: the owner asked for PLF-052 in the 2026-12-18 session.

## Acceptance criteria

- [x] AC-01: Registries that use module constants are discovered without importing them.
- [x] AC-02: An operation with a mutating or unreadable effect never enters the catalog.
- [x] AC-03: Host diagnostics stay the choices for a query that names no service.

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
