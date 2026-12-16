# Ticket 163: Measure Cotutorial executor latency and prevent duplicate dispatch

- **ID**: ticket-163
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-16

## Goal and scope

Measure Cotutorial dispatches with UriBus and semcod/bottlenecks. Avoid duplicate dispatch within one run. Reuse a single environment observation per routing decision for the whole tutorial.

## Acceptance criteria

- [x] AC-01: Failed actions are attempted once per invocation, explicit resume still works, and optional timing logs exclude user data and do not change adapter outcomes.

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

## Measuring a run

Set `COTUTORIAL_PERFORMANCE_LOG` to a separate private JSONL file in an
existing directory. Run Cotutorial normally, then read the file with
`bottlenecks urtlog "$COTUTORIAL_PERFORMANCE_LOG" -f json`. Unset the variable
to disable measurement. Each row describes one call. Do not mix the file with
the plan, replay log or UrtLogStore events.

The operation path starts with `op/proc/cotutorial/executor/`. The timed
operations are Twinerd workflow routing, Twinerd browser and shell dispatch
(including curllm, CDP and KVM), UriBus action dispatch, probes and mutations.
Tool discovery happens once per workflow when the router supports batching.
The routing measurement excludes automatic environment profile detection.
Each new plan observes current capabilities again. Standalone tools and the
legacy runner's direct shell path are outside this instrumentation.

Only fixed adapter names, coarse status and timestamps are recorded. Planned,
blocked and paused calls are omitted. The interval ends at start time plus
monotonic elapsed time. The ordinary execution and audit logs retain their own
contracts. A legacy mirror missing the five record kinds receives the complete
deduplicated JSONL spool and reports its fallback mode.

## Local observations

Two pairs of four-step routing runs with the headless-ci preset on the same
host selected nlp2cmd_forms, vdisplay_control, shell_api_direct and human_gate
in both versions. Tool discovery calls dropped from four to one. The pairs
took 7.37 → 1.77 s and 6.73 → 1.38 s. This measures selection only.

With the local curllm ticket-016 implementation at f9520bb, twelve read-only
wait_selector calls on one local Chrome page all succeeded. The median was
3.19 ms excluding browser launch and attach. Bottlenecks measured all twelve
records and a separate workflow record. No private site or user profile was
used. CI should isolate Twinerd discovery from live sessions and place pytest
fixtures outside the checkout for repository-discovery tests.
