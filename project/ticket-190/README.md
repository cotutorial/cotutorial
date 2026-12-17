# Ticket 190: feat(mcp): load local repo/ApiFit registry from environment for MCP ask

- **ID**: ticket-190
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Let CoTutorial MCP stdio load the local repo/ApiFit registry selected by
`COTUTORIAL_REPO_REGISTRY` for `cotutorial_ask`, failing closed on an invalid
registry file and preserving explicit catalog injection and unset behavior.

## Acceptance criteria

- [ ] AC-01: `serve_mcp_stdio` with `COTUTORIAL_REPO_REGISTRY` routes `cotutorial_ask` through the registry with execution disabled.
- [ ] AC-02: Invalid registry environment returns JSON-RPC `invalid_repo_registry` and exit code 2.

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
