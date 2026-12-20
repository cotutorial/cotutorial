# Ticket 221: Route native Twinerd and surface actions consistently in auto mode

- **ID**: ticket-221
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION — the user requested continued testing of
Heyasa text chat, Subactor autonomy and CoTutorial routing with Twinerd.
Identical encoded actions changed executor when the step prose changed.
Keep native actions on their declared execution path and verify browser
checks in auto mode. Local tests use isolated desktops and test data.

## Acceptance criteria

- [x] AC-01: Single-step and workflow routing agree on supported native
      Twinerd and surface commands with and without twinerd-tui.
- [x] AC-02: Existing approval, privilege and secret boundaries survive.
      Invalid or mixed commands cannot be silently skipped or sent to shell.
- [x] AC-03: Auto mode executes authorized browser read checks and reports
      their actual outcome, with no silent substitution of a probe.
- [x] AC-04: Verify with regression cases and an isolated Heyasa chat.

## Verification

The local suite passed 774 cases with an isolated home directory. The one
case requiring the companion UrtLog checkout passed separately. A real Chrome
tab on a test Twinerd desktop used automatic selection for Heyasa fill, click
and read actions. Both status phrases opened the Subactor panel. A missing
assertion blocked the tutorial. The browser's generic cycle plan still requires
operator approval. No production task ran. A separate regression pairs a
verified file probe with a failing browser assertion and exercises both a
present and a missing file after a successful browser assertion.

The terminal surface exposed a separate wire format issue. The MCP client
receives a character count and a key name as text. Matching these receipts
to the input action belongs to the surface executor, outside this ticket.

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
