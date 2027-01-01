# Ticket 347: Remove machine merge steps and add the merge diagnosis tutorial

- **ID**: ticket-347
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-01

## Goal and scope

Five built-in tutorials told a machine to merge a pull request through the GitHub command line. Only the independent Validator approves and merges. This change replaces those steps with a read of the result and adds a read-only tutorial that names the first reason why a pull request is not merged autonomously. Planfile PLF-44548.

## Acceptance criteria

- [x] AC-01: No machine step of a built-in tutorial merges or approves a pull request; a test checks all templates.
- [x] AC-02: `pr-autonomous-merge-diagnosis` has only read steps, each with an expected output.
- [x] AC-03: The diagnosis names the first blocker: draft or closed, conflict, change request, failed check or missing OneDev verification.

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
