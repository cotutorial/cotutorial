# Ticket 188: fix(templates): mark Plesk connector read steps as needs_probe

- **ID**: ticket-188
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Add explicit `needs_probe` declarations to Plesk site deploy connector read
steps that depend on operator-supplied parameters, restoring fail-closed
verification semantics.

## Acceptance criteria

- [ ] AC-01: No machine read step in `uribus-scenarios.json` lacks a probe declaration.
- [ ] AC-02: Probe and template regression tests pass.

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
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
