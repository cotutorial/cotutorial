# Ticket 353: Preserve registry shell read probes without synthetic process actions

- **ID**: ticket-353
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-02

## Goal and scope

PLF-26074, cotutorial/cotutorial#420. SESSION_EXECUTION_AUTHORIZATION
comes from the owner's instruction to execute the Planfile backlog.
Preserve the distinction between shell read probes and declared actions
when importing a registry document. Retain all executor permissions and
the URI action acceptance checks. Use synthetic data for verification.
Independent review and publication remain separate.

## Acceptance criteria

- [x] AC-01: An actionless shell read stays a probe when loaded by ID.
- [x] AC-02: URI Bus reports the refusal and leaves the shell command unexecuted.
- [x] AC-03: Keep explicit actions, URIs, commands and human steps intact.
- [x] AC-04: Confirm the standard executor can run the probe with explicit consent.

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

## Verification

Three cases failed on the original importer. All seven registry cases pass. The isolated suite passed 1796 tests and 138 subtests. A synthetic loopback registry produced a refusal with no shell marker on URI Bus and three markers with explicit consent on the standard executor. Ticket 354 handles the terminal status separately.
