# Ticket 329: Resolve launcher and example paths for the current home directory

- **ID**: ticket-329
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the requested local correction of
errors observed during G08 and G10 qualification. The fallback for Willman
looked in a specific user's home directory. Three operator hints in the
wheel pointed at that same account. Resolve the legacy fallback within the
current home and keep explicit and PATH selections first. Quote the home
prefix in the displayed commands. Retain the original targets and dry-run
scope. Keep the two touched dispatcher files compatible with the project's
Python checks. Leave return codes available to the existing result handlers.
No dispatch, active installation or publication is authorized.

On 2027-01-01 the owner approved publishing this ticket. agent:claude took it
over from agent:codex; the code is unchanged and main is merged in.

## Acceptance criteria

- [x] AC-01: Explicit and PATH commands take priority and fallback only uses an executable in the current home.
- [x] AC-02: Both template resources use quoted paths for the current home and preserve the original commands.
- [x] AC-03: Exercise missing and unusable interpreters and homes with spaces without starting any dispatcher.

## Local regression checks

Four tests reproduced the issue. All 12 focused checks then passed, including
an additional case for a relative home. The command hints were checked as
data. No displayed command was executed.

- Initial log SHA-256 `f58d5b6c05dbc0f58d241dd43bf958bc715511ed7ed8fc46faf26b9848f65bb6`
- Focused test log SHA-256 `cc14ccdf61dc3d5b725f04b30ab90724d35a21a208af4b727b8c162ff306c298`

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
