# Ticket 129: Add --graph (-g) split-screen terminal view with 40% live DAG route and branches panel

- **ID**: ticket-129
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Add a `-g` / `--graph` terminal split-screen view for `cotutorial run`, `cotutorial registry run`, `cotutorial verify`, and `cotutorial plan`:
- **Left (~60% window width)**: streaming step logs, observed output, `!` actionable lines, and checklist status just as before.
- **Right (~40% window width)**: live DAG panel showing progress bar, current active/blocking step (`NOW:`), route breadcrumb (`PATH:`), explicit fork/join summary (`FORKS:`), and a Unicode tree/DAG diagram (`├─▶`, `└─▶`, `join`) updated live on TTY runs and cleanly aligned on non-TTY pipes.

## Acceptance criteria

- [x] AC-01: `src/cotutorial/graph_view.py` computes ~60%/40% split widths and renders route, forks/joins, and active step state (`✓`, `▶`, `⏸`, `✗`, `○`, `⊘`) cleanly within column bounds.
- [x] AC-02: `run_tutorial` and `execute_tutorial_uribus` accept `on_step_event` (`run_start`, `step_start`, `step_finish`, `run_finish`) and `SplitGraphLiveRenderer` updates the split panel in place on TTY streams.
- [x] AC-03: `cotutorial plan`, `verify`, `run`, and `registry run` support `-g` / `--graph` without breaking `--json` or non-graph output.
- [x] AC-04: `tests/test_graph_view.py`, full `pytest`, and `./project/governance-check.sh` pass.

## Evidence

- `PYTHONPATH=src pytest tests/test_graph_view.py -v` -> `6 passed in 0.77s`.
- `PYTHONPATH=src pytest -q` -> `273 passed in 43.64s` (`GOV-PASS`).
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.
- Live demo run against branching DAG (`cotutorial plan ... -g` and `cotutorial run ... -g`): verified 60% left logs / 40% right DAG panel with route breadcrumb, `⑂` forks, `↪ join`, and `▶`/`⏸` active markers.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
