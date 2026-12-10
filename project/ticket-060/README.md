# Ticket 060: Declare an expected exit code and print the real registry invocation

- **ID**: ticket-060
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

Two gaps the owner hit while running a saved registry task:

1. A step could not state which exit code counts as success, so a command that deliberately pauses
   (a nested `cotutorial run` returns 2 for `awaiting_human`) was reported as a failure.
2. The suggested invocation `!cotutorial run <id>` omitted `--executor shell --yes --cmd …`, so the
   printed fix looked like it should work and did nothing.

Delivered: `registry save --expect-exit N` records the expectation on the step, `models` lifts it onto
`actions[*].expect.exit`, and the executor judges the command against it. When a registry run ends
incomplete, the CLI prints the invocation that actually runs it, with every `--cmd` string and
`--human-done`/`--allow-shell-probes` when the tutorial needs them.

Scope: `src/cotutorial/{models,runner,cli}.py`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to make saved registry tasks
self-explaining and runnable; `ticket-060` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: `expect_exit` lands on the action as `expect.exit`.
- [x] AC-02: a command exiting 2 passes when `expect_exit=2` was declared, exit recorded as 2.
- [x] AC-03: without the declaration the default expectation stays 0.
- [x] AC-04: the hint names `--executor shell --yes`, every `--cmd`, and `--human-done` for human gates.
- [ ] AC-05: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_expect_exit_and_hint.py \
    tests/test_shell_executor.py tests/test_registry_step_command.py  -> 16 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/        -> 122 passed
```

