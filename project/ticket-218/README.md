# Ticket 218: Verify the exact GitEv 1214 catalog identifier

- **ID**: ticket-218
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-18

## Goal and scope

PLF-37268, #276. Accept the exact short or provider-qualified identifier of
DeepSeek Flash 1214 in the authenticated OQLLM catalog for GitEv. Preserve
the project binding and provider checks. Runtime activation is tracked in
subactor/subllm#333. SESSION_EXECUTION_AUTHORIZATION covers the requested
CoTutorial routing fix.

## Acceptance criteria

- [x] AC-01: The canary and GitEv job request the same published ID for both supported spellings.
- [x] AC-02: Catalog drift, model substitution and a different provider block the job.
- [x] AC-03: Missing 1214 blocks chat and the probe explains the catalog failure.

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
