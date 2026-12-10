# Ticket 068: Skipped steps must name the suggested command to authorize

- **ID**: ticket-068
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

My earlier reading of `owner-approval-sweep/step-6-resume-machine-work` was imprecise: the step *does*
declare work, but as `bang_commands` (`wellman adopt …`, `gh pr merge …`). Those are display hints, not
executable declarations — the executor reads `actions[*].cmd` — so `--executor shell` reported "Step
declares no executable command" and moved on, leaving the operator without the next action.

Delivered: when a skipped step carries hints, the message names them and the exact way to authorise
one (`--cmd STEP_ID="<command>"`), and the result records `suggested_commands`. Steps without hints
keep the previous message.

Scope: `src/cotutorial/runner.py`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to keep the shipped runbooks
actionable; `ticket-068` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: a skipped step with hints names them and the `--cmd STEP_ID=` syntax.
- [x] AC-02: `suggested_commands` records the hints on the result.
- [x] AC-03: a step without hints keeps the plain message.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_skipped_hint.py  -> 2 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/                     -> see commit
```

