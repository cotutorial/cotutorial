# Ticket 227: Preserve bounded Subactor decisions in CoTutorial tutorial generation

- **ID**: ticket-227
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION — the user requested continued testing of
Subactor commands in Heyasa text chat with CoTutorial and Twinerd. Direct
requests and text wrapped by the Subactor producer reached the same generic
triage in the local verify worker. Preserve the existing offline decision
when generating a tutorial. Keep approval with the receiving controller.
Do not grant dispatch, change an explicit template or run a real ticket.

## Acceptance criteria

- [x] AC-01: Carry a bounded status or single-cycle decision to a typed
      manual handoff. Bind the exact scope into the serialized plan hash.
- [x] AC-02: Keep refusals, ambiguous text and malformed bindings free of
      executable actions. Retain catalog priority and explicit model policy.
- [x] AC-03: Exercise PL and EN from the real ticket-223 policy and test the
      native Heyasa worker on isolated Subactor/Planfile dispatches.

The installed decision API may return no match or an unrelated interface
proposal. The generator must handle both independently. A missing typed
handoff requires clarification. A refusal must remain blocked. No module
from an unmerged branch is imported. Compare the optional positive handoff
with the separate planner candidate from ticket 223 in an isolated run.
Publishing, activation and the live queue are outside the scope of this ticket.

## Verification

The standalone suite passed 727 tests. Loading the local candidates for
tickets 220 through 223, 225 and 227 together passed 972 tests. All eight
control messages retained their plan hashes through the producer envelope.
Sixteen manual reviews selected no executable actions. A ninth, unrelated
message kept its original scenario. The real Heyasa worker received one
job per synthetic order across two polls of an isolated Planfile service.
Only the explicit status planning request completed. The separate Twinerd
browser test observed one input and one click for an authorized UI step.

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
