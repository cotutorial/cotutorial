# Ticket 200: Regenerate the dockuri projection and catch source drift without the compiler

- **ID**: ticket-200
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

PLF-049 (cotutorial/cotutorial#233). Release 0.12.0 (#203, ticket-173) changed
the version in dockuri.json without rebuilding src/registry/generated. The
projection still pins the old content_sha256, so `wellmanifest_registry check`
reports REG-DRIFT-001. OneDev did not notice: without a wellmanifest/registry
checkout the compiler test returned silently.

## Acceptance criteria

- [x] AC-01: The projection and sidecar are rebuilt; only the source pin changes, the TOON file is unchanged, and the check reports REGISTRY-CHECK-PASS.
- [x] AC-02: A test without the compiler fails when dockuri.json no longer matches the pinned hash.
- [x] AC-03: Without the compiler the DSL check is reported as skipped, not passed.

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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
