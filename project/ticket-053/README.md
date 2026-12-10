# Ticket 053: Stop reporting unverified read steps as passed

- **ID**: ticket-053
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`execute_read_probe(None)` returned `{"status": "passed", "message": "No automated probe
configured."}`. Ticket-050 fixed that for OQL blocks by letting a `TASK` declare a probe, and
ticket-052 stopped mapping command steps onto the read path — but every other `read` step in
every stored tutorial still reported success while observing nothing. This is the residual
recorded in the 052 card.

Delivered: a `read` step without a probe now returns

```json
{"status": "unverified", "message": "No probe configured; this step is not verified."}
```

`unverified` is deliberately **not** one of the statuses (`passed`, `completed`, `skipped`) that
the reducer counts as completed, which gives three consequences for free and no new code:

- the run stops reporting `completed` while steps observed nothing;
- a step depending on an unverified step never runs, because dependencies require a settled
  status;
- the step remains in `ready_machine`, so the terminal view keeps pointing at it.

Scope: `src/cotutorial/runner.py`, the new regression test, the 052 regression test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue; `ticket-053`
allocated through the sanctioned allocator (`leaseRevision 1`, `fencingToken 1`, `agent:cline`).

## Acceptance criteria

- [x] AC-01: a probe-less read step reports `unverified`, never `passed`.
- [x] AC-02: the run is no longer `completed` while such a step exists.
- [x] AC-03: a dependent step stays blocked behind an unverified step.
- [x] AC-04: a read step with a real probe still passes and completes the run.
- [x] AC-05: registry command steps keep working (052 expectations updated to the new status).
- [ ] AC-06: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_read_probe_unverified.py \
    tests/test_registry_step_command.py tests/test_cotutorial.py \
    tests/test_oql_probe_binding.py tests/test_run_receipt.py \
    tests/test_human_step_ack.py tests/test_oql_bridge.py            -> 31 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/        -> 112 passed
```

Migration note: stored tutorials whose read steps carry no probe will now show `ready` instead of
`completed`. That is the intended signal — the fix is to declare a probe (ticket-050 syntax) or a
command, not to restore the silent pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose and raw
command logs are not required delivery output.


## Goal and scope

To be completed from human-owned input.

## Acceptance criteria

- [ ] AC-01: Scope is approved by a human owner.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 36/100 |
| Complexity | M |
| Estimated effort | 37 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
