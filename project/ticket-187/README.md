# Ticket 187: Carry PersonAuth identity into run receipts and name the steps --human-done closes

- **ID**: ticket-187
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

GitHub issue: cotutorial/cotutorial#74 (remaining points 2 and 3; point 1 was fixed by #213).

A receipt written while a PersonAuth session was stored still carried
`actor.identity: null` and `signature: null`, and `--human-done` bulk-completed every
human boundary without naming them.

- `actor_identity` falls back to the stored PersonAuth principal (`source: personauth`)
  after the explicit `COTUTORIAL_RECEIPT_ACTOR` override; the lookup is offline.
- When a stored PersonAuth session exists, the receipt digest is signed with
  `hmac-sha256` keyed by the session token (`signature.keyId` = principal). The digest
  still covers the unsigned body so existing unsigned receipts verify unchanged.
- `verify_run_receipt` validates the signature against the stored session, reports
  `signature: {present, alg, keyId, verified}`, and marks a well-formed signature
  unverified (not an error) when no matching session is available locally.
- Writing a receipt with no actor identity now prints a warning to stderr.
- `--human-done` prints the human step ids it closed on stderr; `--human-step` help
  names the STEP_ID shape (`step-4-owner-approves-the-adoption`).

Documentation of `STEP_ID` and receipt signing in `docs/OPERATIONS.md` is tracked by a
separate integration ticket (docs paths are owned by the integration workstream).

## Acceptance criteria

- [x] AC-01: A stored PersonAuth session fills `actor.identity` with the principal and sets `actor.source: "personauth"`.
- [x] AC-02: With a stored session the receipt digest carries an `hmac-sha256` signature; `verify` confirms it locally.
- [x] AC-03: `verify` reports a well-formed signature as unverified when no matching session exists instead of exiting with an error.
- [x] AC-04: `--receipt-out` without any actor identity warns on stderr.
- [x] AC-05: `--human-done` lists the human boundaries it closes and `--human-step` help names the STEP_ID format.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | L |
| Estimated effort | 63 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
