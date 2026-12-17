# Ticket 176: Route website login and Plesk deploy queries to explicit clarification instead of wrong PersonAuth/no-match

- **ID**: ticket-176
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

During the CoTutorial integration audit (2026-12-17), `cotutorial ask`
mapped a website-login query to `proc://cotutorial/auth/device/start`
(PersonAuth device grant) and a Plesk deployment query to generic
`no_match`. Both are misleading: site login needs a target URL and a
Lockerless entry for the Twinerd scoped-tab executor, and Plesk deployment
is not wired to CoTutorial yet. Return an explicit, inert clarification for
these queries before generic scoring. The user's audit and continuation
request provide SESSION_EXECUTION_AUTHORIZATION for this bounded change.

## Acceptance criteria

- [x] AC-01: Website-login queries return `clarify` with
      `login_target_required` and ask for the page URL and Lockerless entry;
      they never select the PersonAuth device grant.
- [x] AC-02: Device-login (`zaloguj urzadzenie`) still selects
      `proc://cotutorial/auth/device/start`.
- [x] AC-03: Plesk deployment queries return `clarify` with
      `plesk_deploy_not_wired` and name `urirun-connector-plesk`.
- [x] AC-04: Existing DNS/TLS planning and generic decision tests remain green.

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
