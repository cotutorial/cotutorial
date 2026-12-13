# Ticket 130: Split --graph right panel into top DAG and bottom pseudo-graphical GUI screen preview

- **ID**: ticket-130
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

When `--graph` / `-g` runs against a GUI workflow (`--executor twinerd`, `--twinerd`, Twinerd/CDP/KVM actions, or GUI metadata in step results), automatically split the right 40% panel into:
- **Top-right**: DAG window focused around the current active step (with capped indent depth for 30+ step chains).
- **Bottom-right (`├─ GUI SCREEN`)**: Pseudo-graphical screen preview showing either a live PNG pixel mosaic (pure-stdlib PNG decoder -> 24-bit ANSI `▀` or `░▒▓█` shading + `⌖` crosshair), a 2D KVM coordinate crosshair map, or a browser/CDP wireframe card.

## Acceptance criteria

- [x] AC-01: Non-GUI tutorials keep the full right column for DAG; GUI tutorials auto-split cleanly into top DAG + bottom GUI screen while maintaining exact column width bounds.
- [x] AC-02: Pure-stdlib PNG decoder renders live screenshots and cursor crosshair without adding runtime dependencies or writing PNG bytes into run state.
- [x] AC-03: `runner.py`, `uribus_runtime.py`, and `cli.py` propagate GUI session context & transient previews into `SplitGraphLiveRenderer` and final reports.
- [x] AC-04: `tests/test_graph_view.py`, full `pytest`, and `./project/governance-check.sh` pass on `ticket-130`.

## Evidence

- `PYTHONPATH=src pytest tests/test_graph_view.py -v` -> `9 passed in 1.14s`.
- `PYTHONPATH=src pytest -q` -> `276 passed in 66.63s` (`GOV-PASS`).
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.
- Live GUI split demos verified (`digitname-person-sources` wireframe + PNG viewport mosaic with cursor crosshair `⌖`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
