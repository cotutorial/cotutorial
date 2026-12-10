# Ticket 067: Templates that cannot verify must not pretend to

- **ID**: ticket-067
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

Ten of the thirteen machine read steps in `data/uribus-scenarios.json` declared no probe. After
ticket-053 they reported `unverified`, which is honest but useless: the run stops with no explanation,
and steps named `verify-checks`, `reverify`, `verify-plesk-http-200` or `run-the-gate-on-the-branch`
still read like verification while verifying nothing. `owner-approval-sweep` could not start at all
because its first step sat unverified in front of four owner gates.

Delivered:

- probe type `needs_probe`: fails closed, `needs_human: true`, and names the way out —
  `pass --probe STEP_ID=<json probe spec>`. It never pretends to have observed anything.
- all ten probe-less machine read steps now carry `{"type": "needs_probe", "reason": "<step> depends on
  operator-supplied parameters"}`, so a run says what is missing instead of stalling silently.
- with ticket-066's `--probe`, the operator turns each of them into a real verification at run time,
  recorded as `probe_source: override`.

Scope: `src/cotutorial/runner.py`, `src/cotutorial/data/uribus-scenarios.json`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to make the shipped operational runbooks
runnable and honest; `ticket-067` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: no machine read step in the shipped templates lacks a probe.
- [x] AC-02: `needs_probe` fails closed and its message names `--probe`.
- [x] AC-03: an operator override converts such a step into a passing, sourced verification.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_needs_probe.py \
    tests/test_probe_override.py            -> 8 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/  -> 138 passed
```

