# Ticket 058: Make the OQL final safety review a human boundary

- **ID**: ticket-058
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`cotutorial run ops-personauth-vault-fleet-health` stopped at step 1 and exited 2, and every compiled
OQL tutorial had the same defect chain: the synthetic `step-final-safety-review` was a machine `read`
step with **no probe**, so after ticket-053 it reported `unverified`, which kept the run from ever
reaching `completed` and made the CLI exit non-zero even when every real probe passed.

"Confirm safe end-state and protocol report" is a human responsibility, not an observation. The step
is now `actor=human`, `kind=manual`, `boundary_code=final_safety_review`.

Consequence, and the reason this fixes the flow: an operator acknowledges that single gate with
`--human-step step-final-safety-review`, the run reaches `completed`, and the CLI exits 0. Without the
acknowledgement the run honestly waits — the boundary was never machine-checkable and no longer
pretends to be.

Scope: `src/cotutorial/oql_bridge.py`, the new gate test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue and to automate their routine
operations through cotutorial scenarios; `ticket-058` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: the compiled final step is human/manual with `boundary_code=final_safety_review`.
- [x] AC-02: the run pauses at that gate instead of reporting an unverified machine step.
- [x] AC-03: after `--human-step step-final-safety-review` the resumed run reaches `completed`.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_oql_final_gate.py \
    tests/test_oql_bridge.py tests/test_oql_probe_binding.py   -> 15 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/  -> 118 passed
```

Two-phase flow this enables, using the registry task saved by the owner:

```
cotutorial run ops-personauth-vault-fleet-health --executor shell --yes --cmd … # runs probes, stops at the gate
cotutorial run --resume <run-id> --human-step step-final-safety-review --allow-shell-probes
```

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
