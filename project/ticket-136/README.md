# Ticket 136: Expose TUI/GUI/VUI surface discovery and execution in MCP contract and builtin templates

- **ID**: ticket-136
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Expose Co-Tutorial's unified multi-environment TUI, GUI, and VUI surface capabilities (`discover_surfaces` and `--executor surface` fail-closed execution across `local`, `twinerd`, `kasm`, `willmux`, `docker`, and `ssh`) in the SSOT `COTUTORIAL_OPERATIONS` contract (MCP tools `cotutorial_surfaces` / `cotutorial_surface_run`, A2A skill `surfaces`, GBNF grammar, and JSON-RPC `handle_jsonrpc`), plus ship a built-in `multi-surface-tui-gui-vui` scenario template in `builtin-templates.json`.

## Acceptance criteria

- [x] AC-01: Scope is approved and bound to `src/cotutorial/{contracts.py,runner.py,data/builtin-templates.json}` and `tests/test_surface_executor.py`.
- [x] AC-02: `COTUTORIAL_OPERATIONS` + `handle_jsonrpc` expose `cotutorial_surfaces` (read-only) and `cotutorial_surface_run` (`yes=False` fail-closed default) with full SSOT parity.
- [x] AC-03: Built-in template `multi-surface-tui-gui-vui` runs end-to-end across PTY TUI, Twinerd GUI MCP, and `willmux` VUI DSL with verified `cotutorial.run-receipt/v1` output.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
