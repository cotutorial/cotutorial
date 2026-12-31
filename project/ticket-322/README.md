# Ticket 322: Compile an explicitly selected Markdown OQL block with from-oql

- **ID**: ticket-322
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the requested local Markdown import,
tests and qualification only. Preserve the OQL bridge, JSON inputs, read
probes, grants and independent acceptance. No install, publication or deployment.
The source is the supplied Markdown/OQL handoff and its MD01–MD12 matrix.
The implementation session is bounded to 120 minutes with 30 minute checkpoints.

The local continuation covers nested raw documentation examples and the
shared final review text. A pending plan must not claim completed work or
mention equipment unrelated to a read-only review. Preserve the plan hash,
probe selection, grants and human review.

The requested continuation checks inline comments, raw examples, document
metadata, list fence endings and incomplete declarations during explicit
Markdown import. Keep literal code examples and valid standalone OQL intact.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: Select one explicit top-level OQL fence, keep its bytes, order and line range, and reject incomplete or ambiguous input.
- [x] AC-02: Use from-oql and the shared bridge to produce the same preview and plan, with source digests kept outside the plan hash.
- [x] AC-03: Exercise Atlas, invalid syntax, versions, JSON round trips, offline import, probe and grant boundaries, and regressions.

## Local checks

The follow-up reproduced 17 failures with the previous importer. After
the changes, 131 tests passed with each parser and all 9 Rust tests
passed. The new cases check block numbering after metadata and hidden
examples, literal markup, list indentation and malformed declarations.
An explicitly empty expected Git revision now fails import. Omitting
the optional revision still allows the existing ref-existence probe.

The full rerun passed 1521 tests and 138 subtests. The first run failed
the live queue stress test with 181 of 202 tasks complete and 21 pending.
On the rerun all 202 distinct tasks completed. The queue source, the test
and its 15-second deadline were unchanged. This is a timing observation
on the local host. No product queue was used.

### Previous local check

The revised source passed 1488 tests and 138 subtests. The 98 focused
tests passed with the fallback parser and again with OQLOS. All 9 Rust
kernel tests passed. Before the fixes, the first set of regression cases
exposed 10 failures and the adjacent HTML example cases exposed 4 more.

The handoff fixture and dated Scope document each matched the corresponding
standalone OQL preview and plan. Only the title and description of the final
human step changed in the previous Scope tutorial. Both Atlas START files
reported missing OQL with exit 2. The handoff fixture was only compiled
and planned. The separate read-only Scope check found the historical index
marker and stopped at the first missing probe. No execution grant, independent
acceptance or publication was issued.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 64/100 |
| Complexity | L |
| Estimated effort | 66 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
