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

## Acceptance criteria

- [x] AC-01: Select one explicit top-level OQL fence, keep its bytes, order and line range, and reject incomplete or ambiguous input.
- [x] AC-02: Use from-oql and the shared bridge to produce the same preview and plan, with source digests kept outside the plan hash.
- [x] AC-03: Exercise Atlas, invalid syntax, versions, JSON round trips, offline import, probe and grant boundaries, and regressions.

## Local checks

The initial full suite passed 1470 tests and 138 subtests. After adding
the dated filename comparison and materializing the original input bytes
from test fixtures, 114 focused tests and 77 tests with OQLOS passed.
The Rust kernel passed 9 tests. The handoff fixture
was compiled and compared without verifying its probes. In a separate
user-requested check of the dated Scope document, read-only verification
found the historical index marker and stopped at the first missing probe.
No execution grant, independent acceptance or publication was issued.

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
