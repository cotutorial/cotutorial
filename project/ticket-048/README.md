# Ticket 048: PIPE-011 CoTutorial: Adopcja procedur wieloetapowych

- **ID**: ticket-048
- **Owner**: agent:cline (idle takeover 2026-12-10, lease revision 4)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

A multi-stage procedure has more than one human boundary. Today the runner offers only
`--human-done`, which marks **every** pending human step in a single pass, so a
procedure with two gates cannot record "gate A acknowledged, gate B still pending".
Observed directly on 2026-12-09: resuming `owner-decision-gate` marked the supersede
decision completed although the owner had never answered it.

Deliver per-gate acknowledgement:

- `--human-step <STEP_ID>` (repeatable) acknowledges exactly the named human boundary;
  `--human-done` keeps its historical "all pending" meaning, so existing callers and
  scenarios are unaffected.
- The runner fails closed: an id that is unknown or belongs to a machine step raises
  `--human-step refers to unknown or non-human step(s)`.
- The `uribus` executor paths refuse the flag explicitly instead of silently ignoring
  it, because per-gate acknowledgement is implemented only for the standard executor.

Scope is `src/cotutorial/{cli,runner}.py`, the new regression test and this card.

SESSION_EXECUTION_AUTHORIZATION: the repository owner asked for the proposal's smallest
useful slice to be executed; the sanctioned idle takeover transferred this ticket to
`agent:cline` (`leaseRevision 4`, `fencingToken 4`). Merge authority and independent
approval remain outside this authorization.

## Acceptance criteria

- [x] AC-01: `--human-step gate-a` completes gate A and leaves gate B `awaiting_human`.
- [x] AC-02: an unknown or machine step id raises instead of being ignored.
- [x] AC-03: `--human-done` still completes every pending boundary (backward compatible).
- [ ] AC-04: gate and publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_human_step_ack.py   -> 3 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_cotutorial.py \
                                          tests/test_human_step_ack.py                -> 8 passed
./project/governance-check.sh --base origin/main --head HEAD                          -> recorded in the PR
```

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose and raw
command logs are not required delivery output.


## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
