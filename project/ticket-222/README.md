# Ticket 222: Verify Twinerd keyboard input acknowledgements in tutorial surfaces

- **ID**: ticket-222
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION — the user requested continued testing of
Heyasa text chat with Subactor, CoTutorial and Twinerd. During the isolated
test, a completed text insertion was classified as ambiguous and Return never
reached the chat. Restrict compatibility handling to the two observed input
receipts in the existing surface executor.

## Acceptance criteria

- [x] AC-01: Match the complete Twinerd text and key replies to the exact
      requested input on the previously verified target.
- [x] AC-02: Wrong, partial, denied or contradictory replies stop execution
      without recording typed values. Retain all existing checks.
- [x] AC-03: Verify the two-action surface plan on a real isolated desktop,
      then compare with a separate application receipt and observed effects.

## Verification

The local suite passed 740 cases with an isolated home and the companion
UrtLog test passed separately. A joint run with the local ticket-220 and
ticket-221 modules passed 852 cases. Unknown terminal actions and malformed
text cannot send keys. The compatibility check accepts the original Twinerd
character count and key acknowledgement only in the complete RPC envelope.

On an isolated Twinerd desktop both GUI and TUI input reached the Heyasa
status command with a separate successful application receipt. With a local
test bridge and an in-memory queue, one chat command and four real scheduler
ticks (0, 1, 0, 0 tickets executed) completed two plans and four observed
clicks. An incorrect result assertion blocked the run.

A character count only confirms the input request. In a separate terminal
readback test, the default US XKB layout preserved 12 of 20 strings and the
Polish layout preserved 20 of 20. Require an application-level check before
claiming success. No production task ran or keyboard setting changed.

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
