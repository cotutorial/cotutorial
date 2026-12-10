# Ticket 055: Verify a run receipt without trusting its emitter

- **ID**: ticket-055
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

A receipt is only evidence if a consumer can check it. Until now `cotutorial.run-receipt/v1` was
written and never read back: nothing re-derived its digest, and nothing stopped a hand-edited file
from being accepted as a genuine run record. That makes it useless to the governance consumer that
motivated tickets 049 and 054.

Delivered `cotutorial receipt verify PATH [--json]` and `verify_run_receipt()`:

- recomputes the `sha256:` digest over the receipt body and reports `digestMatches`;
- checks the schema is `cotutorial.run-receipt/v1` and that every step carries `id`, `actor`,
  `kind`, `outcome`;
- refuses a symlinked receipt path;
- reports, but never believes, a receipt that claims a `signature` — this verifier does not
  validate signatures, so a claimed one is an error rather than a pass;
- prints `integrity and structure only; this is never approval` on every report.

Exit status is 0 only when the receipt verifies, so an ingestion path can gate on it.

Scope: `src/cotutorial/run_receipt.py`, `src/cotutorial/cli.py`, the verification test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue; `ticket-055` allocated
through the sanctioned allocator (`leaseRevision 1`, `fencingToken 1`, `agent:cline`).

## Acceptance criteria

- [x] AC-01: an untouched receipt verifies (`ok`, `digestMatches`, `schemaMatches`).
- [x] AC-02: a tampered body is reported as a digest mismatch.
- [x] AC-03: an unexpected schema or a step missing required fields is reported.
- [x] AC-04: a claimed signature is reported as unverifiable, never accepted.
- [x] AC-05: a symlinked path is refused.
- [x] AC-06: the CLI exits non-zero when verification fails.
- [ ] AC-07: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_receipt_verify.py \
    tests/test_run_receipt.py                                       -> 9 passed
```

Against a real receipt produced by the operational registry task earlier in this session:

```
cotutorial receipt verify .subactor/cache/ops3/ingestion-48-51.json
  [OK] … digestMatches=True schemaMatches=True steps=3 actor=None
  integrity and structure only; this is never approval
```

## Boundary

Verification proves the file is internally consistent and structurally usable. It says nothing
about who produced it or whether the delivery it describes was merged — that binding stays with the
protected consumer, which is why the report never upgrades to an approval.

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
