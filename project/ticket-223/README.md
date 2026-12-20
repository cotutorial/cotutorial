# Ticket 223: Recognize bounded Subactor chat intents in the offline CoTutorial planner

- **ID**: ticket-223
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION — the user requested continued testing of
Heyasa text chat with Subactor and CoTutorial routing. The installed local
planner returned no match for a Polish cycle, a generic surface operation
for an English cycle and no match for either status query. Add a bounded
offline preview for the observed Heyasa routes in the shared decision code.
No execution, new tool registration, credential lookup or deployment.

## Acceptance criteria

- [x] AC-01: Polish and English status and single-ticket cycle prompts
      identify the same URI and arguments as the Heyasa chat.
- [x] AC-02: Negation, ambiguous requests and unsafe scopes never select
      a write. Respect explicit candidates and diagnostic catalogs.
- [x] AC-03: Verify library, CLI and MCP decisions offline and compare
      with the isolated chat receipts. No preview authorizes execution.

## Verification

The local suite passed 745 tests. The joint run loaded the independent
changes from tickets 220–223 in memory and passed 904 tests. All 35 JSON-RPC
previews from the local stdio server kept execution disabled. The scoped
proposals matched the separate Heyasa application receipts for status on
GUI and TUI and one cycle in each language. Five refused chat messages
also yielded no actionable proposal. The planner leaves malformed identifiers
unresolved, including accented ticket prefixes and non-ASCII digits.

The URI describes a handoff to Heyasa. Executing a plan still depends on
the receiving controller. This ticket does not install or activate a server.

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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
