# Ticket 328: Defer inbox files observed before the first completed write

- **ID**: ticket-328
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the local queue fix requested after
the verified retirement of ticket-257. Planfile PLF-26151 records the
reproduction. A consumer moved an empty JSONL file to processed while
its producer still held the file open. The next write reached the archive
and neither task entered the queue. The same issue affects JSON.

Defer empty or visibly changing reads to a later scan. Preserve valid
files, malformed record isolation, queue policies and operator boundaries.
No live ingestion, replay, deployment, or publication is authorized.
Use 120 active minutes with checkpoints at most 30 minutes apart.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: A paused producer retains the JSON or JSONL name. After the
  first write, ingest both tasks once and keep the original bytes.
- [x] AC-02: A file changed, replaced or removed during the read cannot
  consume stale content or prevent ingestion of another completed file.
- [x] AC-03: Verify malformed record handling, existing queue behavior and
  the concurrent intake test with 42 queues, 202 tasks and its original deadline.

## Local verification

The original reader failed five deterministic checks. Six cases now pass,
including rewriting a file in place without changing its size. The isolated
three-worker run finished all 202 distinct tasks across 42 queues, including
both inbox records. Eight retries were expected. Two bad rows went to
quarantine. The 15-second drain deadline is unchanged.

The reader cannot infer a producer's future writes from a stable nonempty
prefix. Producers writing in stages should close a separate file such as
`batch.jsonl.part` and atomically rename it to a fresh `.jsonl` name on
the same filesystem. Production and independent review remain pending.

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
