# Ticket 103: Extract the duplicated test helpers

- **ID**: ticket-103
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Clean the remaining reDUP test-only findings: share the JSONL fake reader and
the repeated scenario assertions instead of copying them across test files.

## Acceptance criteria

- [x] AC-01: `tests/query_support.py` owns the JSONL fake reader used by both query test fakes.
- [x] AC-02: `tests/scenario_assertions.py` owns the discoverability and machine-probe assertions used by both scenario test modules.
- [x] AC-03: The full suite still passes (202 tests).
- [x] AC-04: reDUP reports no test-helper duplicates except the two deliberate scenario test wrappers.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
