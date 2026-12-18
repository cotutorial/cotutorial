# Ticket 217: Block failed GitEv probes without another model call

- **ID**: ticket-217
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-18

## Goal and scope

PLF-37240, #274. The GitEv preflight correctly failed with model_not_listed,
but the saved run advertised ready and tried to diagnose a failure with
the generic model even when the caller disabled LLM use.
SESSION_EXECUTION_AUTHORIZATION covers the requested CoTutorial routing fix.

## Acceptance criteria

- [x] AC-01: An unsuccessful probe blocks the run and its dependent job.
- [x] AC-02: When the caller disables the LLM, the runner does not ask a different model for a diagnosis.
- [x] AC-03: An explicit resume after recovery executes a dependent job once.

## Example

After assignment, use a machine read step with
`"probe": {"type": "gitev_oqllm"}` and make the GitEv job depend on that
step. The check is read-only for project settings. It uses a synthetic prompt
only when the catalog contains the exact route. The live check returned
`blocked` and `model_not_listed` with no secondary diagnosis.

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
