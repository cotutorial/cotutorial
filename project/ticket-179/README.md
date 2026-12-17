# Ticket 179: Dispatch Plesk connector URIs through urirun from CoTutorial URI actions

- **ID**: ticket-179
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Audit 2026-12-17 found Plesk deployment had no CoTutorial execution path: scheme `plesk://` was rejected by the urirun acceptance gate and had no URI dispatcher. Route `plesk://` actions through the installed urirun CLI and connector entry points with secret-free payload checks, dry-run planning, redaction, and explicit --yes execution. The user's audit and continuation request provide SESSION_EXECUTION_AUTHORIZATION for this bounded change.

## Acceptance criteria

- [x] AC-01: `plesk://` is an allowed URIRun action scheme and dispatches through `urirun run --entry-points --execute --confirm` only when authorized.
- [x] AC-02: Dry-run never calls urirun or the connector; credential-like payload fields are rejected before execution.
- [x] AC-03: Connector output is redacted and an explicit `ok:false` or non-zero exit is reported as failed.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | M |
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
