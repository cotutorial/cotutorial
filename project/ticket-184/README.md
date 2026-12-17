# Ticket 184: feat(registry): generate dynamic workspace ApiFit registry and wire fixos/hostguard NL

- **ID**: ticket-184
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Generate a dynamic workspace repository/ApiFit registry from configured roots
(default `~/github`, including all `semcod/*` and sibling repositories), include
FixOS and Hostguard read operations with labels, and route CoTutorial NL
previews through it with `ask/decide --registry`.

## Acceptance criteria

- [ ] AC-01: Registry discovers all configured Git repositories, records bounded metadata/ApiFit signals, and seals a valid ApiFit catalog with FixOS and Hostguard read operations.
- [ ] AC-02: Local catalog reader serves registry and preview responses, refreshes expiry, and rejects changed digests.
- [ ] AC-03: `repo-registry` writes the registry and `ask/decide --registry` selects FixOS or Hostguard read operations through ApiFit with execution disabled.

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
