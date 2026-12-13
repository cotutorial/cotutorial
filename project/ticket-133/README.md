# Ticket 133: Add OCR and DOM semantic ASCII UI screen renderer for --graph GUI preview

- **ID**: ticket-133
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Render readable semantic ASCII/TUI web page previews in `cotutorial -g` (headings, tabs, buttons, inputs, status banners, links with spatial proportions) using live CDP DOM extraction + zero-dependency Tesseract TSV OCR (plus optional `imgl` bridge), reusing proven architecture from sibling ecosystem repos (`autogrammar/imgl`, `twinerd/twinerd-vision`, `tellmesh/uriocr`, `fin-officer/vhtml`).

- `src/cotutorial/screen_ocr.py`: OCR word/line TSV parser, UI role & font-size classifier, secret redactor, DOM+OCR fusion, optional `imgl` bridge, and collision-free typographic spatial ASCII renderer.
- `src/cotutorial/graph_view.py`: transient CDP DOM semantic snapshot in `capture_live_cdp_preview`, `semantic` / `ocr` / `pixels` / `wireframe` dispatch in `render_gui_preview_panel`, and fresh frame reset in `SplitGraphLiveRenderer`.
- `src/cotutorial/cli.py`: `--gui-mode` option on `run` / `registry run` plus `--help` `60%%`/`40%%` argparse fix.
- `tests/test_screen_ocr.py` & `tests/test_graph_view.py`: unit, integration, and real-`tesseract` smoke coverage.

## Acceptance criteria

- [x] AC-01: Semantic DOM+OCR ASCII screen preview renders legible headings, tabs, buttons, inputs, and status banners within exact panel dimensions.
- [x] AC-02: Tesseract TSV fallback handles `pol+eng`, large screenshots, and dark-theme auto-inversion with SHA-256 caching and zero Python ML dependencies.
- [x] AC-03: `--gui-mode {semantic,ocr,pixels,wireframe}` and subcommand `--help` work cleanly; full `pytest` and `./project/governance-check.sh` pass.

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
| Estimated effort | 60 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
