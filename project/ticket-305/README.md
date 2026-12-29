# Ticket 305: Add deterministic Markdown renderer and CLI flag for bottleneck-report

- **ID**: ticket-305
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

Add `render_bottleneck_markdown()` in `src/cotutorial/bottleneck_report.py` supporting both `BOTTLENECK_REPORT_SCHEMA` and `WINDOW_COMPARISON_SCHEMA` with cell escaping, secret scanning, and non-authority footer fields, wire `--markdown` (mutually exclusive with `--json`/`--jsonl`) into `bottleneck-report` in `src/cotutorial/cli.py`, and add unit and CLI tests in `tests/test_bottleneck_report.py`.

## Acceptance criteria

- [x] AC-01: Deterministic Markdown rendering, cell escaping, schema/secret rejection, CLI `--markdown` (single and `--compare-after`), and format-flag conflict rejection pass tests with `production_gate: HOLD`.
