# Ticket 138: Add tui/gui/vui URI dispatch in UriBus runtime and contract schema parity

- **ID**: ticket-138
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Add first-class `tui://`, `gui://`, and `vui://` surface URI dispatch (plus `proc://cotutorial/surfaces/discover/v1` observation-only probing) inside `cotutorial.uribus_runtime.dispatch_uri_action`, and extend `build_gbnf_grammar()` / `build_tutorial_json_schema()` in `cotutorial.contracts` to admit those schemes. (`dockuri.json` remains separate under the `integration` workstream.)

## Acceptance criteria

- [x] AC-01: Scope is bound to `src/cotutorial/contracts.py`, `src/cotutorial/uribus_runtime.py`, and `tests/test_surface_executor.py`.
- [x] AC-02: `dispatch_uri_action` handles `proc://cotutorial/surfaces/discover/v1` and `tui://`/`gui://`/`vui://` fail-closed (`planned` when `yes=False`, executed via `execute_surface_step` when `yes=True`).
- [x] AC-03: `build_tutorial_json_schema()` and `build_gbnf_grammar()` accept `tui://`, `gui://`, `vui://` URIs cleanly and full pytest + `GOV-PASS` succeed.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | L |
| Estimated effort | 62 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
