# Ticket 148: Add fail-closed JSON-RPC 2.0 MCP stdio server module for wellmanifest/mcp (PLF-009)

- **ID**: ticket-148
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Implement `src/cotutorial/mcp_server.py` (with regression coverage in `tests/test_mcp_server.py`) providing a pure-stdlib fail-closed JSON-RPC 2.0 MCP stdio server exposing `registry_search`, `task_plan`, `surfaces_discover`, and `ecosystem_status` (`PLF-009`), clearing `GOV-MCP-MISSING`.

## Acceptance criteria

- [x] AC-01: `src/cotutorial/mcp_server.py` handles `initialize`, `notifications/initialized`, `ping`, `tools/list`, and `tools/call` for `registry_search`, `task_plan`, `surfaces_discover`, and `ecosystem_status`.
- [x] AC-02: Unknown tools, missing required arguments, and invalid JSON fail closed with standard JSON-RPC errors; all tests in `tests/test_mcp_server.py` pass.
- [x] AC-03: `wellman check` reports zero `GOV-MCP-MISSING` errors and `./project/governance-check.sh --actor agent --base origin/main --head HEAD` passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
