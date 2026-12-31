# Ticket 327: Correlate CoTutorial queue logs with explicit Planfile tickets

- **ID**: ticket-327
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the requested local operational
review and correction of observed errors. In a bounded run, all queue log
records carried a worker task identifier, but none contained a separate
ticket field. A tutorial result can also omit the original Planfile identity.
Implement a read-only comparison of queue list JSON and native queue log
JSONL using the stored task, queue, attempt and explicit ticket fields.
Keep the producer records and historical samples intact. The observation
grants no execution, publication, acceptance or production authority.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: Correlate completed and paused tasks using original queue and log identifiers.
- [x] AC-02: Reject ambiguous, invalid, conflicting and stale evidence without inferring an ID from prose.
- [x] AC-03: Exercise the producer and CLI, verify input immutability and check that private payloads stay out of the report.
- [x] AC-04: Replay the observed run, count omissions and distinguish a local match from an authenticated URI Bus binding.

## Local verification

The full suite passed 1,466 tests and 138 subtests. The offline comparison
matched 25 log rows to 25 queue entries, including six awaiting a person.
The original log rows still lack explicit ticket bindings. No new record
was issued and no ticket was closed.

- Offline comparison SHA-256 `e2a45078356a1e54c73c76f3e740d72420d24c8bdce07ebe304d33302e60e3aa`
- Local test log SHA-256 `a3f0ce9a050948f0fd5560a658e4b6ceb518ab1f2e4fcb7a9423cbe18f280877`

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
