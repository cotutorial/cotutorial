# Ticket 348: Prepare CoTutorial 0.14.0 release metadata

- **ID**: ticket-348
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-01

## Goal and scope

The installed package and `main` both report 0.13.0 with different code. This gives the current code its own number before it is installed. The owner approved the new version and its installation on this host on 2027-01-01.

Minor release since 0.13.0, among others: read-only checks of Markdown scenarios and their refusal by every executing command (ticket-346), a real blocker analysis from the model service (ticket-344), no machine merge steps and the pull request merge diagnosis (ticket-347), paths for the current home (ticket-329).

No upload: cotutorial is not on PyPI, the package is marked `Private :: Do Not Upload`, and its build dependency `sorust` is not published either.

## Acceptance criteria

- [x] AC-01: Every version source says 0.14.0, the registry projection is rebuilt, and the dependencies are unchanged.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 72/100 |
| Complexity | L |
| Estimated effort | 77 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
