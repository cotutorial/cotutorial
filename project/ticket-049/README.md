# Ticket 049: Emit a signed run receipt for every cotutorial run

- **ID**: ticket-049
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

Repository governance settles a merged ticket only when it can read a verified terminal
receipt. Cotutorial runs today leave a local `cotutorial.run/v1` record and nothing that
another system can consume, so a merged delivery keeps its lease `claimed` — observed
directly on `lockerless-py`, where three merged tickets could not be settled
(`matching_merged_receipt_required`) because no receipt existed anywhere.

Deliver `cotutorial.run-receipt/v1`, emitted on demand with `--receipt-out PATH`:

- plan digest, run id, overall status, per-step `{id, actor, kind, probe, outcome, message}`
- a canonical `sha256:` digest over the receipt body
- `signature: null` with an explicit note — **unsigned receipts are evidence, never
  approval**; per-identity signing is a separate delivery
- refuses to write through a symlink

Scope: `src/cotutorial/run_receipt.py`, `src/cotutorial/runner.py`,
`src/cotutorial/cli.py`, the regression test and this card. Only the standard executor
emits receipts; the `uribus` paths refuse the flag explicitly.

SESSION_EXECUTION_AUTHORIZATION: the repository owner asked to continue the
lockerless/cotutorial proposal; `ticket-049` was allocated through the sanctioned
allocator with `leaseRevision 1` / `fencingToken 1` for `agent:cline`.

## Acceptance criteria

- [x] AC-01: `--receipt-out` writes a `cotutorial.run-receipt/v1` file for a run.
- [x] AC-02: the receipt carries the plan digest, run id and every step outcome.
- [x] AC-03: the receipt is explicitly unsigned and says so.
- [x] AC-04: writing through a symlink is refused.
- [ ] AC-05: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_run_receipt.py \
                                          tests/test_human_step_ack.py   -> 6 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_cotutorial.py -> 5 passed
```

## Known blocker for publication

The repository still has a stale remote branch `ticket/041-bump-v0-9-2` (its single
commit predates 1810 lines of tests present on `main`, and it has no open pull request),
so `governance / remote lifecycle` fails on any new PR. The branch must be reconciled
(rebase or authorised discard) before this delivery can be published.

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
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
