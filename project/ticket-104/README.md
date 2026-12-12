# Ticket 104: Parameterize the duplicated scenario probe test

- **ID**: ticket-104
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Remove the last reDUP test-only group: one parametrized test now covers the
machine probe contract for both built-in scenarios instead of two identical
8-line wrappers.

## Acceptance criteria

- [x] AC-01: `tests/test_builtin_scenario_probes.py` covers env-secrets-to-lockerless and terminal-lease-settlement.
- [x] AC-02: The two duplicated wrappers are removed from the scenario test modules.
- [x] AC-03: The full suite passes (202 tests) and reDUP reports 0 duplicate groups.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
