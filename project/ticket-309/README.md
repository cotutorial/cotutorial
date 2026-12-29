# Ticket 309: Add deterministic Markdown renderer and --markdown flag to wellman-gate-probe

- **ID**: ticket-309
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

Add `render_wellman_probe_markdown()` to `src/cotutorial/wellman_gate_probe.py`, wire mutually exclusive `--markdown` into `plan` and `evaluate` subcommands, and add unit and CLI tests in `tests/test_wellman_gate_probe.py`.

## Acceptance criteria

- [x] AC-01: Deterministic Markdown rendering, cell escaping, schema/secret rejection, CLI `--markdown` (`plan` and `evaluate`), and `--json --markdown` conflict rejection pass tests with `production_gate: HOLD`.
