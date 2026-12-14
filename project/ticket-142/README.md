# Ticket 142: Add twinerd-tui optional extra and migrate SPDX license metadata in pyproject

- **ID**: ticket-142
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Update `pyproject.toml` (tracking `PLF-007`) to declare the `tui = ["twinerd-tui>=0.1.0"]` optional extra and migrate deprecated `license = { file = "LICENSE" }` metadata to SPDX `license = "Apache-2.0"` + `license-files = ["LICENSE"]`.

## Acceptance criteria

- [x] AC-01: `pyproject.toml` declares `license = "Apache-2.0"`, `license-files = ["LICENSE"]`, and `[project.optional-dependencies].tui = ["twinerd-tui>=0.1.0"]`.
- [x] AC-02: `./project/governance-check.sh --actor agent --base origin/main --head HEAD` passes (`GOV-PASS`).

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
| Estimated effort | 56 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
