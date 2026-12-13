# Ticket 128: Match twinerd-mcp KVM schemas (client_id, key, button int, desktop_wait) and surface KVM error diagnostics

- **ID**: ticket-128
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Align `execute_kvm_tab_action` with the exact `twinerd-mcp` tool schemas verified against the live MCP server:
- Pass `client_id="cotutorial-twinerd-tab"` (matching `control_acquire`) on `desktop_click`, `desktop_drag`, `desktop_scroll`, `text_insert`, and `keyboard_press`.
- Pass `"key"` (not `"combo"`) on `keyboard_press`, integer `button` (`1|2|3`) on `desktop_click`/`desktop_drag`, and `{"seconds": ...}` on `desktop_wait`.
- Surface redacted MCP `texts`/`data` error text on failed KVM actions.

## Acceptance criteria

- [x] AC-01: Unit tests verify `client_id`, `key`, integer `button`, `desktop_wait`, and surfaced KVM error diagnostics.
- [x] AC-02: Live 16-step CDP+KVM test (`digitname-e2e-full-20261213`) passes 16/16 end-to-end.

## Evidence

- `PYTHONPATH=src pytest tests/test_twinerd_tab_executor.py -q` -> `13 passed in 0.88s`.
- `PYTHONPATH=src pytest -q` -> `267 passed in 41.11s`.
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.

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
