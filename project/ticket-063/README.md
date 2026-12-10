# Ticket 063: Generated runbook must not fake the post-action verification

- **ID**: ticket-063
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

The deterministic fallback runbook (`custom-operational-triage`) generated a machine step titled
"Re-verify operational state after owner action" carrying the **same** `oqllm_ready` probe as its own
precondition step. It therefore repeated the readiness reading and reported it as verification of an
effect it never measured — the exact fiction the rest of this workstream removes.

Delivered: that step is now an owner confirmation (`actor=human`, `kind=manual`,
`boundary_code=owner_effect_confirmed`) with a description stating that only the owner can confirm the
effect and how it was observed. The precondition step keeps its readiness probe untouched.

Scope: `src/cotutorial/oqllm_bridge.py`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue; `ticket-063` allocated
through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: the post-action step is human/manual with `boundary_code=owner_effect_confirmed` and no probe.
- [x] AC-02: the precondition step keeps its `oqllm_ready` probe.
- [x] AC-03: a runbook run completes only when the effect is confirmed.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_runbook_post_action.py  -> 3 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/                           -> see commit
```

