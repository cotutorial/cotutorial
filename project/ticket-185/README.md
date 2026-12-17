# Ticket 185: Report to-oql stage failures and refuse confident wrong-template generation

- **ID**: ticket-185
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

GitHub issue: cotutorial/cotutorial#95.

`to-oql` surfaced only a generic error for an unmatched NL description and hid whether the deterministic rules or the OQLLM fallback failed. `generate` accepted a weak template match (score 0.36) and returned a neighbouring operation as a confident plan.

- `nl_to_oql_scenario` now names the failing stage: deterministic rules, OQLLM not requested, OQLLM credentials unavailable, or the provider failure message (redacted).
- `_oqllm_scenario_fallback` reports the failure reason instead of swallowing it.
- `generate_tutorial` requires a template score of at least 0.5; below it the generic triage fallback states that no template matched and points to `--template` or a scenario file.

## Acceptance criteria

- [x] AC-01: `to-oql` names the failing stage (rules vs OQLLM) and includes a redacted provider failure reason.
- [x] AC-02: A below-threshold template score returns the generic triage plan marked `deterministic-fallback`, not a confident neighbouring template.
- [x] AC-03: A confident template match is still returned with `template-matched(score=...)`.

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
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
