# Ticket 097: Add cotutorial query DSL and TUI over UriBus JSONL

- **ID**: ticket-097
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Add `cotutorial query "<sql subset>"` and `cotutorial tui` over
`~/.config/cotutorial/runs/*.uribus.jsonl` (override with
`COTUTORIAL_RUNS_DIR`). The parser and executor belong to `uribus.query`; this
ticket only adapts cotutorial run discovery, CLI options and the TUI source.

SESSION_EXECUTION_AUTHORIZATION: The user asked to execute the
`docs/analysis/uribus-and-cotutorial-query-handoff.md` tasks on 2026-12-12 and
then said `kontynuuj` for the next tasks.

## Acceptance criteria

- [x] AC-01: `cotutorial query` accepts `select from where group by order by limit`, comparison operators, `in`, `like`, `and/or/not`, `now() - interval`, and `since`/`until`.
- [x] AC-02: Output formats `table|json|jsonl|csv`, plus `--limit`, `--sort`, `--run-id`, `--kind`, `--status` filter from the real run directory.
- [x] AC-03: The same grammar comes from `uribus.query`; cotutorial does not duplicate the parser.
- [x] AC-04: `cotutorial tui` and `cotutorial query --tui` use the shared headless TUI model with live tail, filter, SQL sort, group by run, detail, failure highlighting and export.
- [x] AC-05: Tests cover the query adapter, CLI output, filters, missing backend/runs, TUI dispatch and the headless TUI model.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
