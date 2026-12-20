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

The operator continued the Twinerd test on 2026-12-20. The Heyasa terminal
accepts the Polish genitive in “stan autonomii Subactora” and “jeden cykl
Subactora”. Align those two previews with the web chat, retaining the exact
ticket and never converting a preview into permission to execute.

## Acceptance criteria

- [x] AC-01: Polish and English status and single-ticket cycle prompts
      identify the same URI and arguments as the Heyasa chat.
- [x] AC-02: Negation, ambiguous requests and unsafe scopes never select
      a write. Respect explicit candidates and diagnostic catalogs.
- [x] AC-03: Verify library, CLI and MCP decisions offline and compare
      with the isolated chat receipts. No preview authorizes execution.

## Verification

The follow-up passed 70 focused tests and all 763 checkout tests. Both
orders of 24 messages in the signed-in Twinerd browser reached this local
planner once per message. Each run produced four status previews, four
single-ticket previews, six refusals and ten clarification requests. The
inflected status and cycle both worked, with PLF-0042 unchanged. No model
call, stored action or execution request resulted. Thirteen of the new
checks had failed before this change.

## Earlier verification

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
