# Ticket 203: feat(registry): discover read-only operations from static api-registry.json manifests

- **ID**: ticket-203
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Discover read-only operations from repository-local static `api-registry.json`
manifests, merge them with `poa_registry` findings, and filter out mutating or
confirmation-gated endpoints.

## Acceptance criteria

- [ ] AC-01: Static `api-registry.json` read endpoints are admitted and labeled; non-read and mutating endpoints are excluded.
- [ ] AC-02: Existing registry, FixOS, Hostguard, CLI and MCP tests remain green.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
