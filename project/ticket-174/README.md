# Ticket 174: Verify diagnostic catalog selections with ApiFit and URTLog

- **ID**: ticket-174
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-16

## Goal and scope

PLF-030 / GitHub #190, catalog preview slice. SESSION_EXECUTION_AUTHORIZATION
comes from the operator's ecosystem integration request and continuation.
Use the caller's existing URTLog read adapter to discover and confirm a
read-only operation. ApiFit verifies the catalog and maps arguments. The
chooser receives only candidate IDs admitted by the caller and the catalog.
This internal API leaves CLI, MCP, D1 inference and packaging to their
integration slices.

## Acceptance criteria

- [x] AC-01: Discovery intersects the caller's allowed IDs and the current ApiFit contract.
- [x] AC-02: Confirm the same catalog and operation under the same read context.
- [x] AC-03: Return an inert, digest-bound plan and deny incompatible arguments,
      expired or changed catalogs, or a refused or invented ID.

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
