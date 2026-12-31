# Ticket 330: Bind shell probe output digests into run receipts

- **ID**: ticket-330
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

`cotutorial.run-receipt/v1` carries stdout digests for executed commands but not for read probes, so a probe
output replaced by another of the same length leaves a valid receipt (Scope Ecosystem Atlas r6.84, HST-11).
The runner already computes the digest of the full output. Bind it into the receipt and let
`verify_run_receipt` compare saved outputs with it.

`SESSION_EXECUTION_AUTHORIZATION`: the user approved this ticket, the fix and its test in the session of
2026-12-30, without push.

Out of scope: a `receipt verify` CLI option (`src/cotutorial/cli.py` is reserved by ticket-322), the
`docs/OPERATIONS.md` update (owned by the integration workstream), and digests of files a step writes.

## Acceptance criteria

- [x] AC-01: A receipt step carries `probeEvidence` with the exit status and digest of the full probe stdout, for passed and failed shell probes, never the raw output.
- [x] AC-02: `verify_run_receipt(step_outputs=...)` rejects a same-length output swap and fails closed on unbound, duplicate or unreadable input.
- [x] AC-03: Receipts written before this change still verify.
- [x] AC-04: New tests fail on the previous code; the full suite and `./project/governance-check.sh` pass.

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
