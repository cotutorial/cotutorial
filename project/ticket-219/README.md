# Ticket 219: Recognize Twinerd desktop notification results

- **ID**: ticket-219
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: Continue the tracked CoTutorial fix from
[cotutorial/cotutorial#278](https://github.com/cotutorial/cotutorial/issues/278).
Interpret the documented Twinerd `sent` response for `desktop_notify` in the
MCP outcome parser and cover it in the existing Twinerd guard tests. Source
changes require the controller's editing lease.

## Acceptance criteria

- [ ] AC-01: A boolean `sent: true` acknowledges only `desktop_notify`.
  Preserve refusal, error and ambiguity handling for false or malformed replies.
- [ ] AC-02: A guide opens on the selected target after a confirmed notification
  and stops before browser launch when the notification fails.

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
