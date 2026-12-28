# Ticket 269: Preserve command tail in shell probe timeout messages for long worktree paths

- **ID**: ticket-269
- **Owner**: agent:antigravity (requested by human owner continuation in session)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-28
- **Authorization**: `SESSION_EXECUTION_AUTHORIZATION` — user continuation resolving the single `tests/test_runner_honesty.py:80` failure observed during the Atlas r6.38 N01 full governed pytest run (`ticket-267` / PR `#345`).

## Goal and scope

Preserve both the executable prefix and the command tail (with secret redaction intact) inside `_timed_out_probe()` timeout messages when the command exceeds 200 characters (such as `wellmanifest/worktrees` v5 slugged worktree paths).

Allowed paths:
- `src/cotutorial/runner.py`
- `tests/test_runner_honesty.py`

## Acceptance criteria

- [x] AC-01: Disjoint `BUG/P1` ticket allocated via `./project/new-ticket.sh`.
- [ ] AC-02: `_format_command_preview()` keeps redacted preview `<= 200` chars with `...` preserving both head and tail.
- [ ] AC-03: Regression test verifies long worktree path preserves `time.sleep` and redacts synthetic secret tokens.
- [ ] AC-04: Full governed `pytest` suite (`108` files via `wellman run`), `./project/governance-check.sh`, and `wellman check` pass with `0` errors / `0` failures.
- [ ] AC-05: PR reviewed and merged independently by `app/ifuri-validator-agent`.
