# Ticket 259: Show verified Google scan progress and timestamped Twinerd guides

- **ID**: ticket-259
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-28

## Goal and scope

Bind the Twinerd guide to an actual run when available. Expose read-only Google scan progress through the existing local run list, an exact run lookup and a private static guide.

## Acceptance criteria

- [x] AC-01: Report page counts, retained rows, repeated observations and rejected rows without billing content.
- [x] AC-02: Keep interactive, partial, missing, stale and complete states distinct. Validate the run, plan and final evidence.
- [x] AC-03: Render the actual bound run or an explicitly unknown snapshot. Status reads cannot launch or resume work.

## Operator readback

Run `cotutorial google-scan --vm default --year 2026` after the initial
login and enrollment described in ticket-258. Use the same checkout or the
same COTUTORIAL_RUNS_DIR to read the result. Each attempt gets its own ID.
Find it using `cotutorial runs --local` or the command result. Inspect the
specific attempt with `cotutorial google-scan --status RUN_ID`. This opens
no browser and returns zero only for a complete, validated snapshot.
The guide path is included in the command result. Refresh the local HTML
manually to see the last write. Remote copies are static.

The existing GET /local/runs list includes these local read-only summaries.
Each attempt writes private files under google-scans inside the run directory.
Only counters, normalized reasons and plan metadata are projected. Counts are
per source. Repeated observations on overlapping pages do not establish that
a purchase was charged twice. Do not sum Gmail receipts with payment rows.

The CLI and list reread snapshots on demand. A running scan with no update for
five minutes is STALE. Missing, inconsistent or unreadable evidence is UNKNOWN.
An interactive wait requires the operator. Partial exports stay partial.
An integrity digest links the local run ID, plan, timestamp and results.
It grants no execution authority and makes no statement of independent review.
Run a new scan after login. Reading a snapshot never replays a step.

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
| Estimated effort | 69 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
