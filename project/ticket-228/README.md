# Ticket 228: Keep missing operational tutorial files local (PLF-36520)

- **ID**: ticket-228
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. Continue the owner’s Heyasa operational workflow in CoTutorial. A missing local JSON file was offered to the registry and generation. Explicit local tutorial paths must remain local, including when a file is missing or its JSON has no tutorial object. Guard the portal lookup boundary shared by plan, verification and execution. Preserve valid files, remote tutorial IDs and intentional prose. No server, artifact, credential or permission changes.

## Acceptance criteria

- [x] AC-01: Reject missing local paths with a concise local error before any model, registry request or generated steps.
- [x] AC-02: Cover absolute, relative, home-relative, file URI and platform-specific paths, directories and unusable JSON. Preserve valid tutorials, registry IDs, portal URLs and natural language.
- [x] AC-03: Exercise real CLI plan, verify and run on missing local tutorial inputs with network calls forbidden. Recheck the Heyasa verification workflow.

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
