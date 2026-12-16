# Ticket 155: Shell probe without EXPECT must fail on nonzero exit

- **ID**: ticket-155
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-16

## Goal and scope

A `shell` read probe that declared no `expect.exit` was graded as passed whatever its exit code,
so a failing verification command (`verify_public.py` exiting 1, a pipe split by `shlex` exiting 2)
showed `[passed]`. Requested by the owner while preparing deploy tutorials on 2026-12-16.
Scope: `_probe_expectation_failures` defaults `exit` to 0; declared exits are unchanged.

## Acceptance criteria

- [x] AC-01: A shell probe without EXPECT that exits nonzero fails with `EXPECT exit 0, got N`.
- [x] AC-02: A probe with only `stdout_*` clauses still requires exit 0.
- [x] AC-03: A declared `expect.exit` keeps working (`tests/test_shell_probe_default_exit.py`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
