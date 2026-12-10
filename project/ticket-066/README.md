# Ticket 066: Let the operator supply a probe at run time

- **ID**: ticket-066
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

A shipped template cannot know the repository, PR number or URL a verification step needs, so 10 of
the 13 machine read steps in `data/uribus-scenarios.json` carry no probe. After ticket-053 they report
`unverified`, and a run whose first step is unverified never starts — `owner-approval-sweep` is blocked
at step 1 by exactly this.

Delivered `--probe STEP_ID=<json>` on `run` and `registry run`: the operator supplies the missing probe
at run time, the way `--cmd` supplies commands.

- the override wins over the tutorial's own probe, and the step result records
  `probe_source: "override"` so the receipt shows where the probe came from;
- invalid JSON, a non-object body, a missing probe `type`, or an unknown step id is refused;
- a `shell` override still needs `--allow-shell-probes`, so the override cannot become a bypass.

Scope: `src/cotutorial/runner.py`, `src/cotutorial/cli.py`, the new test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to make the shipped operational
runbooks runnable; `ticket-066` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: an override makes a previously unverifiable read step verify (source recorded).
- [x] AC-02: an unknown step id in `--probe` is refused.
- [x] AC-03: invalid JSON and a body without `type` are refused.
- [x] AC-04: a `shell` override still fails closed without `--allow-shell-probes`.
- [ ] AC-05: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_probe_override.py  -> 5 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/                      -> see commit
```

Example for a shipped template step that needs a repository:

```
cotutorial run theme.json --probe 'step-4-verify-checks={"type":"shell","command":"gh pr checks 65","expect":{"exit":0}}' --allow-shell-probes
```

