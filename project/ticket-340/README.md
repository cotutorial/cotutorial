# Ticket 340: Expose markdown_plan in full MCP CLI profile

- **ID**: ticket-340
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

`cotutorial mcp` CLI invokes `serve_mcp_stdio(profile="full")`, which delegates
`tools/list` and `tools/call` to `runner.py`. Because `markdown_plan` was only
registered in `mcp_server.py` (`profile="standard"`), calling `markdown_plan`
through `cotutorial mcp` returned `-32601 Unknown tool: markdown_plan` while
`python -m cotutorial.mcp_server` succeeded.

Expose the read-only `markdown_plan` tool (`execution_authorized=False`) in
`profile="full"` inside `src/cotutorial/mcp_server.py` and add regression
coverage in `tests/test_mcp_server.py`.

Authorization: `SESSION_EXECUTION_AUTHORIZATION` from the owner's continuation
request to complete and verify the `cotutorial` release smoke tests and fix
observed integration gaps.

## Acceptance criteria

- [x] AC-01: `handle_jsonrpc_message({"method": "tools/list"}, profile="full")` includes `markdown_plan` without removing existing `full` or local tools.
- [x] AC-02: `handle_jsonrpc_message({"method": "tools/call", "params": {"name": "markdown_plan", ...}}, profile="full")` returns `isError: false`, `execution_authorized: false`, and wave plan for a valid `cotutorial.md`, and `-32602` for non-scenario Markdown.
- [x] AC-03: Targeted `tests/test_mcp_server.py` and `./project/governance-check.sh` pass.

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
