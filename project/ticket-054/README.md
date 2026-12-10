# Ticket 054: Carry executed step commands in the run receipt

- **ID**: ticket-054
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

The receipt from ticket-049 records an outcome per step, but not the commands that produced it.
During this session's operational runs that mattered: to answer "what actually ran, and with what
exit status?", I had to open the stored run state in `.subactor/recovery/cotutorial/runs/` — the
receipt alone was not self-contained evidence.

Delivered: every receipt step now carries

```json
"commands": [{"command": "git status --porcelain=v1 -b", "exit": 0, "stdoutSha256": "…"}]
```

and `null` when the step executed nothing. Raw stdout is deliberately **not** included: a receipt
should be shareable without leaking whatever a command happened to print, while `stdoutSha256` and
the exit status still make the execution auditable against a re-run.

Scope: `src/cotutorial/run_receipt.py`, the receipt regression test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue; `ticket-054` allocated
through the sanctioned allocator (`leaseRevision 1`, `fencingToken 1`, `agent:cline`).

## Acceptance criteria

- [x] AC-01: an executed step's receipt entry carries command, exit and `stdoutSha256`.
- [x] AC-02: raw stdout is absent from the receipt.
- [x] AC-03: a step that executed nothing carries `commands: null`.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_run_receipt.py \
    tests/test_shell_executor.py tests/test_read_probe_unverified.py \
    tests/test_registry_step_command.py                               -> 18 passed
```

## Why it is scoped this small

2.4 (verified ingestion for already-merged PRs) is where this session's remaining debt lives
(tickets 048–051), but its home is the controller and the governance standard, not this
repository. This ticket only makes the cotutorial artefact good enough to be *consumed* by such
an ingestion path: command text, exit status and a stdout digest are exactly the fields a verifier
needs, and none of them require trusting the emitting process.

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
