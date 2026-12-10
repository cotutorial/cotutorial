# Ticket 051: Execute allowlisted step commands with a shell executor

- **ID**: ticket-051
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

A mutating step authorized with `--yes` was recorded as
`{"status": "passed", "message": "Authorized mutating step plan ready."}` — no command ran,
nothing was observed, and the run still read as success. That makes the registry path a
checklist that reports like an executor. This is proposal item 1.2.

Delivered `--executor shell` on `run` and `registry run`:

- A step's commands come from `actions[*].cmd`, or from an operator binding
  `--cmd STEP_ID=COMMAND`.
- Approval is **exact string equality**: `--cmd "make test"` permits that command for a step
  that declares it. No prefix matching, no wildcards, no implicit widening. A declared
  command that is not approved leaves the step `awaiting_human` and names the missing string
  instead of running it.
- Execution reuses the probe engine from 1.1: `shlex` split, no shell interpreter, per-command
  timeout, `exit` and `stdoutSha256` recorded. The first non-zero exit fails the step, so the
  run cannot continue past a broken command.
- A step that declares nothing is `skipped` with that reason — visibly not executed rather
  than silently "passed".
- `--yes` (and the TellMesh grant where the step requires it) still gates execution; the
  executor decides *how*, not *whether*.

Scope: `src/cotutorial/{runner,cli}.py`, the new regression test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue the proposal;
`ticket-051` allocated through the sanctioned allocator (`leaseRevision 1`, `fencingToken 1`,
`agent:cline`).

## Acceptance criteria

- [x] AC-01: `--executor shell` executes an allowlisted command and records exit + stdout digest.
- [x] AC-02: a non-zero exit fails the step and the run is not reported completed.
- [x] AC-03: a declared but unapproved command is refused, and it provably never runs.
- [x] AC-04: `--cmd STEP_ID=COMMAND` binds one command to one step.
- [x] AC-05: a step with no declared command is `skipped`, not `passed`.
- [x] AC-06: shell metacharacters stay literal under the executor.
- [x] AC-07: the standard executor still only plans (no execution).
- [ ] AC-08: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_shell_executor.py   -> 7 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_cotutorial.py \
    tests/test_run_receipt.py tests/test_human_step_ack.py \
    tests/test_oql_probe_binding.py tests/test_oql_bridge.py                         -> 24 passed
```

End-to-end through the real CLI on a one-step tutorial:

```
run FILE --executor shell --yes --cmd 'echo e2e'
  -> [completed] 1/1 steps; apply [passed]; "1 step command(s) exited 0."; exit=0
run FILE --executor shell --yes
  -> apply [awaiting_human]
     "Declared step command(s) are not allowlisted; pass --cmd with the exact string: echo e2e"
```

Offline test environment note: the shared venv cannot install `sorust[build]==0.1.0` without
network, so tests run against `src/` with the compiled `_native`/`.so` copied in and a manifest
recomputed from the worktree's own file digests. Those artifacts are removed before commit.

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
