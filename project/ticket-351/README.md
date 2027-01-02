# Ticket 351: Qualify sanitized Atlas observations with explicit runtime and causal evidence (PLF-44589)

- **ID**: ticket-351
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-02

## Goal and scope

PLF-44589, cotutorial/cotutorial#463. Collect explicit local owner observations for the unchanged r6.103 integration probe. SESSION_EXECUTION_AUTHORIZATION covers the read-only research tool and its tests. Keep production on HOLD and preserve gaps in evidence. No external writes or service changes.

## Acceptance criteria

- [x] AC-01: Sanitized OWNER_READBACK JSON passes integration-qualification-0.1/start.sh with real runtime_source_sha, one 5-stage causal trace, and exact CI pair or records explicit UNKNOWN reasons
- [x] AC-02: cotutorial 0.14.0 compatibility with atlas-r6103 readback runners is documented with exact source SHA and zero production mutation

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 47 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
