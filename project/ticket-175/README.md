# Ticket 175: Share an admitted read catalog across CoTutorial ask decide and MCP

- **ID**: ticket-175
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-17

## Goal and scope

PLF-030 / GitHub #190, shared session-bound decision. The user's
ecosystem integration request and continuation provide
SESSION_EXECUTION_AUTHORIZATION. A trusted host supplies read-only catalog
access, allowed operation IDs with labels, and already prepared arguments.
The same selector and inert plan are used by the ask and decide APIs and by
MCP stdio when the host supplies this context. CLI option, package pin and
service rollout are tracked separately.

## Acceptance criteria

- [x] AC-01: Ask, decide and MCP return the same verified catalog preview.
- [x] AC-02: Catalog or model refusal cannot fall through to another route.
- [x] AC-03: The client cannot supply session authority in MCP messages, and
      existing calls without an admitted context keep their behavior.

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
| Estimated effort | 60 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
