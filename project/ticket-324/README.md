# Ticket 324: Keep routing proposals separate from execution grants across decide interfaces

- **ID**: ticket-324
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the requested local correction and
qualification of the inconsistent flags in the Atlas CoTutorial readback.
Keep the selected URI, ranking, model vote, risk gates and denial reasons.
Only the existing execution boundary can authorize an effect. This work
does not include publication, installation, deployment or granting access.
The session is bounded to 120 active minutes with 30 minute checkpoints.

The operator subsequently requested local operational trials and corrections
for errors found during those trials (SESSION_EXECUTION_AUTHORIZATION).
The Twin Owner question selected an unrelated Lockerless operation. Correct
false positives in the offline matcher within the existing file scope.
Preserve the ranking of supported requests, policy gates and offline mode.
The owner's separate Bash selection applies only to interactive sessions.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: A routing proposal and its nested recommendation both deny execution.
- [x] AC-02: Keep policy refusals, supported catalog previews and source selection intact.
- [x] AC-03: Verify offline CLI, mock model responses, MCP, A2A and the conformance vectors.
- [x] AC-04: Incidental words in descriptions and a shared product name
  cannot select an unrelated action. Require clarification on unmatched
  questions and keep both execution flags false in every mode.

## Local checks

Six regression checks reproduced the mismatch before the fix. After the
change 188 focused tests, the full suite with URTLog (1417 tests and 138
subtests), and 9 Rust tests passed. The 13 routing vectors cover 7 proposals
and 6 blocked decisions. A positive model vote remains diagnostic.

The existing CLI derives its exit code from execution permission for
ordinary routes. A proposal now exits 2 instead of 0. Read `decision.status`
to distinguish `proposed` from `blocked`. Diagnostic catalog plans retain
exit code 0. Offline comparisons preserved the selected URI, probabilities,
risk and refusal reasons. No live model, execution grant, publication or
independent acceptance was involved.

The follow-up exercise included 14 operator questions about the Atlas gates.
After the routing fix, the Twin Owner question asks for clarification and
the explicit CoTutorial status query proposes the health operation. No
question granted permission. The offline checks cover Polish and English,
all three autonomy modes, constrained candidates and supported previews.
The follow-up passed 225 focused tests, then 1455 tests and 138 subtests
in the ticket checkout. The separate package qualification uses the
combined sources from the related local tickets.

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
