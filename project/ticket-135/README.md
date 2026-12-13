# Ticket 135: Add unified multi-environment TUI, GUI, and VUI surface executor

- **ID**: ticket-135
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Add a unified multi-environment **TUI / GUI / VUI** surface executor
(`--executor surface`, `--surface {auto,tui,gui,vui}`,
`--env {local,twinerd,kasm,willmux,docker,ssh}`, `--env-target`) and read-only
`cotutorial surfaces` capability probe in `src/cotutorial/surface_executor.py`,
`src/cotutorial/runner.py`, `src/cotutorial/cli.py`, and
`tests/test_surface_executor.py`.

## Acceptance criteria

- [x] AC-01: TUI (`pty_run`, `tmux_*`, `willmux_run`, `shellmux_profile`), GUI (`twinerd_mcp`, `kasm_*`, `willmux`, `local_x11`), and VUI (`voice_dispatch`, `voice_test`, `assert_voice_dsl`, `tts_speak`) run fail-closed behind `--yes`, secret redaction, and `cotutorial.run-receipt/v1`.
- [x] AC-02: Targeted pytest suites, ruff check, live TUI/GUI/VUI smoke run, and `./project/governance-check.sh` pass cleanly.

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
