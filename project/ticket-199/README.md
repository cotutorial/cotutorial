# Ticket 199: feat(mcp): add --registry option to cotutorial mcp CLI

- **ID**: ticket-199
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Add an explicit `--registry PATH` option to `cotutorial mcp` to build and pass
the local repo/ApiFit `DiagnosticCatalog` into MCP stdio, failing closed on an
invalid file.

## Acceptance criteria

- [ ] AC-01: `cotutorial mcp --registry` passes a catalog with FixOS and Hostguard operations to `serve_mcp_stdio`.
- [ ] AC-02: An invalid registry path returns exit code 2.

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
