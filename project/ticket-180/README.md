# Ticket 180: Add Plesk site deployment plan and gated apply templates using the plesk connector

- **ID**: ticket-180
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Audit 2026-12-17 found no routine Plesk deployment tutorial even though urirun-connector-plesk exposes site sync routes. Add plan (dry-run plus human review) and apply (owner-confirmed plan_hash plus signed grant) templates so CoTutorial can analyze and execute Plesk deployment through the connector without carrying credentials. The user's audit and continuation request provide SESSION_EXECUTION_AUTHORIZATION for this bounded change.

## Acceptance criteria

- [x] AC-01: `plesk-site-deploy-plan` runs connector readiness, docroot, methods and dry-run sync (apply=false) with a human review gate.
- [x] AC-02: `plesk-site-deploy-apply` applies only with owner-confirmed plan_hash and apply_grant, then re-reads docroot.
- [x] AC-03: Both templates render all variables and validate offline.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 68/100 |
| Complexity | M |
| Estimated effort | 59 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
