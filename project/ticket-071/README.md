# Ticket 071: Restore green main: quarantine-triage read steps declare needs_probe instead of pretending to verify (ticket-067 rule)

- **ID**: ticket-071
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

cotutorial main is red since #70 (ticket-069): the new `quarantine-triage` scenario has two
machine `read` steps without a probe, which ticket-067 forbids
(`tests/test_needs_probe.py::test_no_machine_read_step_pretends_to_verify`). Every cotutorial
PR therefore fails the local OneDev gate (subactor/onedev-agent ticket-1164).

Both steps (`step-1-inventory-quarantine`, `step-4-prove-allocation-unblocked`) now declare
`{"type": "needs_probe", "reason": ...}`, the same fail-closed form used by the other
scenarios whose verification depends on operator-supplied parameters. They report
`needs_human` and name `--probe` instead of passing unverified.

## Acceptance criteria

- [x] AC-01: The ticket-1164 OneDev profile passes on this branch in the executor image (`--network none`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
