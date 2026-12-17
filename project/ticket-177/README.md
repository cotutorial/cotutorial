# Ticket 177: Add Twinerd scoped-tab website login template backed by Lockerless credentials

- **ID**: ticket-177
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Audit 2026-12-17 found no built-in routine website-login flow: login queries mapped to PersonAuth and credentials were only available as low-level twinerd actions. Add a builtin template that navigates a domain-bound Twinerd tab, fills credentials leased from Lockerless in memory, submits, and verifies the signed-in page. The user's audit and continuation request provide SESSION_EXECUTION_AUTHORIZATION for this bounded change.

## Acceptance criteria

- [x] AC-01: Builtin template `twinerd-lockerless-site-login` renders all variables and validates.
- [x] AC-02: Credential fills lease Lockerless in memory and never echo secrets in results.
- [x] AC-03: An origin mismatch fails closed before any lease or browser action.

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
