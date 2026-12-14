# Ticket 137: Expose twinerd-tui color themes, resizable split ratios and html desktop GUI modes in CLI

- **ID**: ticket-137
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Expose the new `twinerd-tui` visual themes, 3-pane `◉` resizable split ratios, and HTML/desktop GUI preview modes directly through `cotutorial`'s `graph_view` facade and CLI (`plan`, `verify`, `run`, `registry run`).

- `src/cotutorial/graph_view.py`: re-export `COLOR_MODES`, `GUI_MODES`, `render_html_to_ascii`, `render_interactive_ascii_html`, `render_desktop_vm_screen`, `ResizableWorkspaceController`, `compute_3pane_geometry`, `build_heyasa_workspace_state` and forward `color_mode`, `gui_mode`, `x_split`, `y_split`, and `show_handle`.
- `src/cotutorial/cli.py`: add `--theme`, `--x-split`, `--y-split`, and expand `--gui-mode` (`auto`, `semantic`, `ocr`, `pixels`, `wireframe`, `html`, `desktop`).
- `tests/test_graph_view.py`: test color themes, `◉` resizable split rendering, HTML/desktop GUI modes, Heyasa workspace export, and CLI argument parsing.

## Acceptance criteria

- [x] AC-01: `cotutorial` CLI (`plan`, `verify`, `run`, `registry run`) accepts `--theme`, `--x-split`, `--y-split`, and extended `--gui-mode` and forwards them to `twinerd_tui`.
- [x] AC-02: Unit tests in `tests/test_graph_view.py` and `tests/test_screen_ocr.py` pass without regressions.
- [x] AC-03: `./project/governance-check.sh --actor agent --base main --head HEAD` returns `GOV-PASS`.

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
