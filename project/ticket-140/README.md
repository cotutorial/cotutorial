# Ticket 140: Stop Twinerd execution on MCP failure or unmatched VM identity

- **ID**: ticket-140
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

TWIN-155 and TWIN-141. Stop dependent CoTutorial steps when Twinerd returns an error, refusal, timeout or indeterminate result. Resolve the requested VM unambiguously before launching, observing or taking control. Preserve offline planning.

## Acceptance criteria

- [x] AC-01: GUI, TUI and voice actions record failure without copying MCP payloads. Dependent actions do not run.
- [x] AC-02: Resolve only an exact identity and matching display. Reject missing or duplicate matches before side effects.
- [x] AC-03: Verify success, refusal and ambiguous targets with offline regression tests and run governance checks.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 64/100 |
| Complexity | L |
| Estimated effort | 78 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
