# Ticket 131: Fit --graph split panels to full terminal window size and live SIGWINCH resize

- **ID**: ticket-131
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Make `cotutorial`'s `-g` / `--graph` split-screen view scale cleanly to the live terminal window dimensions across compact and fullscreen terminals:
- `detect_terminal_size()` reads live `os.get_terminal_size()` ioctl on TTY streams ahead of stale `COLUMNS`/`LINES` env vars.
- Remove the 14-row cap on the bottom-right `├─ GUI SCREEN` panel and balance the right 40% panel ~50% top (DAG) / ~50% bottom (GUI preview) via exact `max_total_rows` budgeting.
- Cap DAG indentation (`min(12, max(6, width // 4))`) so wide windows do not waste horizontal space on linear staircasing.
- Preserve PNG aspect ratio with letterboxing + accurate `⌖` crosshair mapping in `render_png_to_canvas()`.
- Handle `SIGWINCH` live window resize events cleanly in `SplitGraphLiveRenderer`.

## Acceptance criteria

- [x] AC-01: Tall (200x52) and compact (90x24) viewports fill exact terminal height with ~50/50 top/bottom split and capped indent (`<= 12` cols).
- [x] AC-02: `detect_terminal_size()` prefers live TTY dimensions over stale env vars; `render_png_to_canvas()` preserves screenshot aspect ratio and maps `⌖` crosshair cleanly.
- [x] AC-03: `SplitGraphLiveRenderer` installs/restores `SIGWINCH` cleanly on TTY runs and repaints immediately at the new window size.
- [x] AC-04: `tests/test_graph_view.py` (12 tests), full `pytest`, and `./project/governance-check.sh` pass.

## Evidence

- `PYTHONPATH=src pytest tests/test_graph_view.py -v` -> `12 passed`.
- `PYTHONPATH=src pytest -q` -> `279 passed`.
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
