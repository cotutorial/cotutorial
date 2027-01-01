# Ticket 344: Get a real blocker analysis from the model service and never return invented commands

- **ID**: ticket-344
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION: use cotutorial with api.oqllm.com to resolve pull requests that do not merge autonomously. The analysis of a failed step always returned the fallback: the default model is an operation router that never answers with a root cause, and the 262144 token budget with a JSON answer was refused by the text route (HTTP 500/502). The error was swallowed. When a text model did answer, it returned commands that do not exist.

## Acceptance criteria

- [x] AC-01: Without configuration the analysis asks a text model with a bounded answer; a configured model is kept.
- [x] AC-02: Only commands and links that the step declares are returned, and a human boundary stays with the human.
- [x] AC-03: A fallback names its reason without private text.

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
