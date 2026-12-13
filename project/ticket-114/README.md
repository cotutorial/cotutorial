# Ticket 114: Accept allow_shell keyword in test_uribus_runtime execute_read_probe monkeypatch

- **ID**: ticket-114
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Accept the `allow_shell` keyword argument in the `execute_read_probe` monkeypatch inside `tests/test_uribus_runtime.py::test_github_app_template_emits_all_5_modes_upcoming_grants_and_step4_dry_run` so the full Cotutorial test suite passes cleanly against `uribus_runtime.py`.

## Acceptance criteria

- [x] AC-01: `test_github_app_template_emits_all_5_modes_upcoming_grants_and_step4_dry_run` accepts `**_kwargs` in its `execute_read_probe` monkeypatch and passes together with all other tests (`226 passed, 0 failed`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
