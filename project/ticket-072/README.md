# Ticket 072: Show command stderr when a shell probe fails

- **ID**: ticket-072
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

A failing probe only reported the expectation (`EXPECT exit 0, got 1`). The command itself usually
explains why on stderr — `sweep_param.py` says `SWEEP_SECRET is not set`, which is the whole answer —
and that text was dropped, so the operator saw a number and no reason.

Delivered: a failed expectation now appends the redacted, truncated stderr tail to the message and
records `stderrSha256`. Silent commands keep the short message, and redaction keeps a failure message
shareable.

Scope: `src/cotutorial/runner.py`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to make probe failures self-explaining;
`ticket-072` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: a failing probe includes the command's stderr text in the message.
- [x] AC-02: `stderrSha256` is recorded for evidence.
- [x] AC-03: a silent failure keeps the short message.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_probe_stderr.py  -> 2 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/                     -> see commit
```

