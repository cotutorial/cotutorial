# Ticket 240: fix(queue): classify koru infrastructure_error with bounded retry and escalation

- **ID**: ticket-240
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-21

## Goal and scope

To be completed from human-owned input.

## Acceptance criteria

- [ ] AC-01: Scope is approved by a human owner.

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

## Summary (ticket-240 / PLF-36525)

- Classifies `koru queue: status=infrastructure_error` (plus `environment_error`, `import_error`, `dependency_error`) under `error_class="infrastructure_error"` in `src/cotutorial/queue_autonomous.py`.
- Applies bounded retries (`max_infra_retries=2`) and escalates to `quarantined` (`infrastructure_escalation=True`) once the attempt cap is reached.
- Adds unit and end-to-end `ContinuousQueueRunner` tests in `tests/test_queue_autonomous.py`.
