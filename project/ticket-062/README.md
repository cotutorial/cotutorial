# Ticket 062: Report allowlist entries that no step used

- **ID**: ticket-062
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

The owner ran `registry run ops-x --executor shell --yes --cmd "echo a" --human-done`. The run reported
`[completed] 3/3`, but no step in `ops-x` declares `echo a`: the allowlist entry authorised nothing and
said nothing. An unused entry is a typo or a stale habit, and silence turns it into a false belief that
something was permissioned.

Delivered: after a run, every `--cmd` entry that matches no declared step command is listed. The split
reuses the executor's own parser, so a `STEP=CMD` binding naming an unknown step id is reported too.

Scope: `src/cotutorial/cli.py`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue; `ticket-062` allocated
through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: a used entry is not reported.
- [x] AC-02: an entry no step declares is reported (the `echo a` case).
- [x] AC-03: a `STEP=CMD` binding for an unknown step is reported.
- [x] AC-04: a binding for a known step is not reported.
- [ ] AC-05: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_unused_allowlist.py \
    tests/test_expect_exit_and_hint.py   -> 9 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/  -> see commit log
```

