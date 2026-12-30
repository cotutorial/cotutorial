# Ticket 323: Document and qualify the local Markdown OQL import

- **ID**: ticket-323
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the local instructions and evidence
report for ticket-322. Keep the existing release work untouched. No deployment,
installation, publication, acceptance decision or Atlas operations.
Time budget is 120 minutes, with checkpoints every 30 minutes.

The report is part of the existing indexed developer guide. Preparation
of a new standalone analysis stopped on seven findings in older Atlas
documents. The index is also reserved by the observed branch delta for
ticket-224. The read-only audit of the explicitly selected developer guide
reports its existing metadata issue in both the base and candidate.
No index, adoption policy or historical report is changed here.

## Acceptance criteria

- [x] AC-01: Explain explicit selection, output, preview, plan and the separate verification boundary using a self-contained example.
- [x] AC-02: Report the implementation revision, MD01–MD12 results, limits and a separate documentation check.

## Local checks

The CLI at `c03d2aec1681fda89502fc09382caf6dd871fb59` compiled the guide
directly. The printed and saved tutorial matched. The plan contained two
steps. Verification of this synthetic example stopped at `needs_probe`
with exit code 1. The separate documentation format audit returned the
same eight findings for an explicit check of the guide on both revisions.
Formal acceptance remains pending.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 47 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
