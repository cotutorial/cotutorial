# Ticket 182: Reconcile UriBus and ApiFit dependency metadata

- **ID**: ticket-182
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

- **Completes**: PLF-012

GitHub issue: cotutorial/cotutorial#171.

`uritime/uribus` renamed its distribution to `uribus` and now pins
`uritime-urtlog>=0.4.3`. cotutorial still declared `uritime-uribus` pinned to a
Git checkout revision, so installed metadata and the runtime environment
disagreed. Declare the published names and lower bounds (`uribus>=0.1.0`,
`uritime-urtlog>=0.4.3`), add the optional `apifit>=0.4.1` extra and update the
query/development docs. The minimal install stays without the TUI. The clean
environment verification and package-name messages are delivered in the
application follow-up.

## Acceptance criteria

- [x] AC-01: Required dependencies are `uribus>=0.1.0` and `uritime-urtlog>=0.4.3`; the old Git pin is gone.
- [x] AC-02: `apifit>=0.4.1` is an optional extra; TUI remains an optional extra.
- [x] AC-03: docs/DEVELOPMENT.md and docs/query.md name the published packages and extras.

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
| Estimated effort | 58 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
