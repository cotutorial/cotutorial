# Ticket 226: Report the live Heyasa² release in CoTutorial CLI and local MCP (PLF-36519)

- **ID**: ticket-226
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. The owner asked CoTutorial to check the active Heyasa² update now and for future releases. The previous status checks demonstrate public availability but a healthy old process can pass them. Use the fixed HTTPS host and the worker digest added by heyasa/app-heyasa-com#188. Preserve the existing public status and the separate deployment boundary.

## Acceptance criteria

- [x] AC-01: Surface a separate worker verdict and verify the reviewed Sorust digest through normal Polish and English commands and the local MCP status call.
- [x] AC-02: Never confirm a missing, invalid, ambiguous, stale or mismatched version. Report only bounded, validated public metadata for a legacy worker. Keep the profile path and all private data out of output.
- [x] AC-03: Exercise real CLI and stdio MCP locally, test failure cases and verify the public observation without credentials, restarts or changes to the deployment gate.

## Local usage

Run `cotutorial ask "Sprawdź wersję Heyasa2"` for a release check. The local MCP operation `cotutorial_heyasa_status` returns the public checks plus a separate worker verdict. In the operator's `heyasa2-release.json` profile, `sorustManifest` can point to the absolute path of the reviewed `packages/heyasa2-sorust/release.json`. Choose a trusted checkout. The command accepts no path or remote host override. An older worker can report file modification dates that help investigate a restart. Only a matching running digest confirms the release.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 64/100 |
| Complexity | L |
| Estimated effort | 68 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
