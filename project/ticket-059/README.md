# Ticket 059: Apply acknowledged human steps after machine waves

- **ID**: ticket-059
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`cotutorial run ops-personauth-vault-fleet-health --human-done --allow-shell-probes` did nothing: the
gate stayed `awaiting_human`. The acknowledgement pass ran before the execution pass, and a gate whose
dependency had not settled yet cannot be acknowledged — so `--human-done`/`--human-step` were inert in
any single invocation and always required a second `--resume`.

Delivered: after the wave pass, acknowledged gates are applied again, and when that acknowledged
anything the run continues on its saved state. One invocation now reaches `completed`; the recursion is
bounded by the number of human boundaries because each pass acknowledges at least one.

Scope: `src/cotutorial/runner.py`, the gate test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to make the registry task runnable as one
command; `ticket-059` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: one invocation with `--human-done` reaches `completed` on a machine-probe + human-gate tutorial.
- [x] AC-02: the two-phase `run` then `run --resume --human-step` flow still works.
- [x] AC-03: `--human-step` still fails closed on unknown or non-human step ids.
- [ ] AC-04: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_oql_final_gate.py \
    tests/test_human_step_ack.py tests/test_shell_executor.py \
    tests/test_read_probe_unverified.py                 -> 13 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/     -> 118 passed
```

After this lands, the registry task becomes a single command:

```
cotutorial registry run ops-personauth-vault-fleet-health --executor shell --yes --cmd … --cmd …
```

where the second command carries `--human-done --allow-shell-probes`.

