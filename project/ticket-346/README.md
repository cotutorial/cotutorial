# Ticket 346: Verify Markdown scenarios read-only and close the run bypass

- **ID**: ticket-346
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-01

## Goal and scope

`cotutorial verify` runs the read probes of the one JSON plan in a local Markdown scenario, as it does for a JSON tutorial. Running such a document stays refused. The refusal from ticket-336 had gaps: `run --var`, `run --executor uribus`, `registry run --executor uribus` and `twinerd demo` read the plan first and then executed it. They are closed here.

This delivers the read-only part of PLF-44482. The shorthand that runs a document is not included; running Markdown needs a separate owner decision.

## Acceptance criteria

- [x] AC-01: `verify` checks a Markdown scenario, also with `--var`. Shell probes still need `--allow-shell-probes` and no step changes anything.
- [x] AC-02: Every command that can execute a plan refuses a Markdown scenario before it reads it.
- [x] AC-03: A saved check of a Markdown scenario cannot be resumed as a run.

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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
