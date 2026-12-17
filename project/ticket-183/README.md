# Ticket 183: Name the uribus package in query diagnostics and cover dependency metadata

- **ID**: ticket-183
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

- **Completes**: PLF-012

GitHub issue: cotutorial/cotutorial#171, application part after ticket-182.

The query backend diagnostics still name the retired `uritime-uribus`
distribution, and the dependency metadata had no regression test. Name the
published `uribus` package in the query error and module docs, and add a
repeatable test covering the published dependency names and bounds, the optional
`apifit`/`tui` extras, the absence of a Git pin, the docs and the missing-backend
diagnostic when no checkout fallback path exists.

## Acceptance criteria

- [x] AC-01: `QueryBackendUnavailable` and module docs name `uribus`, not `uritime-uribus`.
- [x] AC-02: A test asserts the published dependency names/bounds, optional extras, absence of a Git pin and docs references.
- [x] AC-03: The missing-backend diagnostic test runs without any checkout fallback path.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | L |
| Estimated effort | 62 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
