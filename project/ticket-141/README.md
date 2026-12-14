# Ticket 141: Add --ascii-html-out and --heyasa-state-out snapshot export flags to CLI

- **ID**: ticket-141
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Add `--ascii-html-out PATH` and `--heyasa-state-out PATH` snapshot export flags (tracking `PLF-006`) across `cotutorial plan`, `cotutorial run`, and `cotutorial registry run` via `export_ascii_html_snapshot` and `export_heyasa_workspace_state` in `src/cotutorial/graph_view.py`.

## Acceptance criteria

- [x] AC-01: `--ascii-html-out` writes interactive HTML/CSS ASCII browser snapshots via `twinerd_tui.html_ascii.render_interactive_ascii_html`.
- [x] AC-02: `--heyasa-state-out` writes canonical `willcore.workspace-state/v1` JSON via `twinerd_tui.resizable_layout.build_heyasa_workspace_state`.
- [x] AC-03: Unit + CLI tests in `tests/test_graph_view.py` and `./project/governance-check.sh` pass (`GOV-PASS`).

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
