# Ticket 052: Make registry-saved step commands executable

- **ID**: ticket-052
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`cotutorial registry save --cmd C` publishes each step as `{"command": C}`, while the shell
executor from ticket-051 reads `actions[*].cmd`. `Tutorial.from_dict` dropped the `command`
key entirely, so a tutorial saved through the registry and then run with
`--executor shell` reported "Step declares no executable command" for every step — the
registry path could store operations but still not execute them.

Delivered:

- `steps[*].command` (string or list of strings) is lifted onto `actions[*].cmd`, so a saved
  registry tutorial is runnable without changing the registry payload shape.
- A step that declares a command but no `kind` is classed as `write`, not `read`. As `read` it
  went to the probe engine, where a missing probe returns
  `{"status": "passed", "message": "No automated probe configured."}` — the same silent pass
  that 1.1 removed for OQL blocks.
- Steps without any command keep `read` and their existing behaviour.

Scope: `src/cotutorial/models.py`, the new regression test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue the proposal and to
define operational tasks through the private registry; `ticket-052` allocated through the
sanctioned allocator (`leaseRevision 1`, `fencingToken 1`, `agent:cline`).

## Acceptance criteria

- [x] AC-01: `steps[*].command` becomes `actions[{"cmd": …}]`.
- [x] AC-02: a command list maps to several actions in order.
- [x] AC-03: a step with a command and no kind is `write`, so the executor handles it.
- [x] AC-04: a registry payload round-trips through the shell executor (real exit + stdout).
- [x] AC-05: the registry-normalized `{"uri": "shell://local/exec", "payload": {"command": …}}`
  action is executable, while a non-`shell://` payload is never treated as a command.
- [ ] AC-06: publication through exact-head protected CI and the Validator.

## Known residual (not fixed here, deliberately)

A `read` step with no probe still reports `{"status": "passed", "message": "No automated probe
configured."}`. That is the generic-tutorial sibling of the defect fixed for OQL in ticket-050:
the run claims success without observing anything. It is asserted explicitly in
`tests/test_registry_step_command.py` so the behaviour is visible rather than assumed away,
and it needs its own ticket with a deliberate migration (skipped vs failed vs needs_probe),
because changing it alters every stored tutorial that relies on the current pass.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_registry_step_command.py \
    tests/test_shell_executor.py tests/test_cotutorial.py tests/test_oql_probe_binding.py \
    tests/test_run_receipt.py tests/test_human_step_ack.py tests/test_oql_bridge.py  -> 34 passed
```

Live registry round-trip (private PersonAuth registry, `principal: pa:308a7574…`, `owner_only`):

```
cotutorial registry save --id ops-cotutorial-lease-receipt-gap --visibility private --cmd …
cotutorial registry run  ops-cotutorial-lease-receipt-gap --executor shell --yes --cmd … \
    --receipt-out run-receipt.json
  -> 4/4 steps passed, receipt cotutorial.run-receipt/v1, overallStatus completed
     step-1  exit 0  ## main...origin/main
     step-2  exit 0  leases 29 claimed [ticket-001 … ticket-048, 049, 050, 051]
     step-3  exit 0  rows 15 last receipt:github-pr:cotutorial/cotutorial:47
     step-4  exit 0  missing receipts for PRs [48, 49, 50, 51, 52]
```

The first run of that same task reported every step `skipped` — that failure is what exposed
the `shell://` payload shape this ticket now supports.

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
