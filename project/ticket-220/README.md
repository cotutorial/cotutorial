# Ticket 220: Verify Subactor UriRun outcomes before completing tutorial steps

- **ID**: ticket-220
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

The HeyAsa/Subactor routing investigation reproduced completed CoTutorial
runs for zero-dispatch plans, denials and pending UriRun responses. Keep
the Subactor UriBus action, step, dependent actions and run consistent
with the actual outcome. Use synthetic responses only.

SESSION_EXECUTION_AUTHORIZATION: the user asked to test Subactor autonomy
through HeyAsa, examine CoTutorial routing and continue after diagnosis.
This slice is a local correction of the reproduced completion defects.
No live mutation, grant issue, publication or deployment.

## Acceptance criteria

- [x] AC-01: Unconfigured or unapproved execution cannot report completion.
- [x] AC-02: Negative, pending or invalid responses cannot advance the DAG.
- [x] AC-03: A confirmed successful response permits normal progress.
- [x] AC-04: Verify the actual runtime with isolated UriRun replies.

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

- Built the checkout's locked Rust kernel. All 130 selected tests passed,
  including the Subactor, UriBus, UriRun gate, routing and receipt suites.
- Passed the URI from the HeyAsa chat plan into a synthetic tutorial. A local
  HTTP responder returned denial, asynchronous acceptance, a mismatched
  ticket and a matching bounded execution receipt. Only the matching receipt
  completed the run. The first three CLI invocations exited with code 1.
- This verifies the interface with a simulated transport. It does not configure
  a live UriRun connector or put CoTutorial in the HeyAsa dispatch path.
