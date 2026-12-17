# Ticket 202: feat(registry): discover FixOS canonical read operations from ask profiles

- **ID**: ticket-202
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Discover FixOS read-only `CANONICAL_OPERATIONS` and `_PHRASES` from repository
manifests, normalize their URIs, filter mutating entries, and balance the
eight-operation ApiFit read-choice limit across services.

## Acceptance criteria

- [ ] AC-01: FixOS read operations are discovered with `proc://` URIs and service-prefixed labels; mutating entries are excluded.
- [ ] AC-02: Above eight operations, DiagnosticCatalog includes choices round-robin and retains Hostguard operations.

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
