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

## Acceptance criteria

- [x] AC-01: A routing proposal and its nested recommendation both deny execution.
- [x] AC-02: Keep policy refusals, supported catalog previews and source selection intact.
- [x] AC-03: Verify offline CLI, mock model responses, MCP, A2A and the conformance vectors.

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
