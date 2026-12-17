# Ticket 186: fix(registry): disambiguate FixOS and Hostguard NL labels

- **ID**: ticket-186
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Disambiguate FixOS and Hostguard ApiFit operation labels with service-name
prefixes so local NL routing selects the intended read operation reliably.

## Acceptance criteria

- [ ] AC-01: FixOS labels start with `FixOS: ` and Hostguard labels start with `Hostguard: ` while catalog validation stays green.
- [ ] AC-02: Existing catalog preview and NL integration tests stay green.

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
