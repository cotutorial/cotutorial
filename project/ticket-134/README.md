# Ticket 134: Delegate graph_view and screen_ocr to standalone twinerd-tui package

- **ID**: ticket-134
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Refactor `src/cotutorial/screen_ocr.py` and `src/cotutorial/graph_view.py` into thin `REUSE-011` facades (`<= 150` lines each) delegating all PNG, OCR, semantic ASCII screen rendering, live CDP capture, and split-screen DAG rendering to `twinerd/twinerd-tui`.

## Acceptance criteria

- [x] AC-01: Both `src/cotutorial/screen_ocr.py` and `src/cotutorial/graph_view.py` are `<= 150` lines.
- [x] AC-02: Unmodified `tests/test_screen_ocr.py` and `tests/test_graph_view.py` (18 tests) and full `pytest -q` (287 tests) pass with `TWINERD_TUI_SRC` pointing at `twinerd-tui/src`.
- [x] AC-03: `./project/governance-check.sh --actor agent --base origin/main --head HEAD` passes with 0 errors and 0 warnings.
