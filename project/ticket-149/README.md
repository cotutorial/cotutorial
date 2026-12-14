# Ticket 149: Make task_router CLI auto-executor dry-run test deterministic in offline CI

- **ID**: ticket-149
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Make `tests/test_task_router.py::test_resolve_router_env_and_cli_route_and_auto_executor` deterministic in networkless OneDev verification where `step-1-probe-org-apps` reports `needs_human: true` (exit code `1`) while preserving strict `cotutorial.run/v1` JSON schema assertions.

## Acceptance criteria

- [x] AC-01: Update `tests/test_task_router.py` so `rc == 1` is accepted only when `run.step_results` explicitly reports `needs_human: true`, while `0`/`2` remain valid otherwise and unexpected failures still fail.
- [x] AC-02: Verify `tests/test_task_router.py`, `./project/governance-check.sh`, and `wellman check` pass with 0 errors.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
