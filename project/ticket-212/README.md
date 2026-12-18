# Ticket 212: Reuse the live Chrome of a Twinerd profile instead of starting another

- **ID**: ticket-212
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-18

## Goal and scope

Fix issue #258: every Twinerd run started another Chrome on a profile that a running
Chrome already used, after deleting its lock files.

SESSION_EXECUTION_AUTHORIZATION: the owner approved starting with #258 (2026-12-18).

## Acceptance criteria

- [x] AC-01: A live Chrome on the profile is found without `DevToolsActivePort` and reused.
- [x] AC-02: Lock files are removed only when no local Chrome uses the profile.
- [x] AC-03: An explicit `--cdp-port` that cannot be used fails with a clear message.
- [x] AC-04: The step message in the receipt names the CDP port and any browser left open.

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
| Estimated effort | 69 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
