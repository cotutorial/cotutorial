# Ticket 189: Document STEP_ID format, receipt PersonAuth identity and --human-done scope in OPERATIONS.md

- **ID**: ticket-189
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

Companion documentation ticket for cotutorial/cotutorial#74; the runtime behavior
lands in ticket-187 (PR #224). `docs/OPERATIONS.md` is owned by the integration
workstream, so the documentation is delivered separately.

- Section 3 explains the `STEP_ID` format for `--human-step` (exact step id; OQL block
  ids are `step-<N>-<slug of the block name>`, `a-z0-9`, 48-char cutoff, `-<N>` on
  collision) and that `--human-done` is bulk and lists the ids it closes on stderr.
- Section 6 documents receipt actor resolution (`COTUTORIAL_RECEIPT_ACTOR`, then the
  stored PersonAuth principal with `source: personauth`), the `hmac-sha256` signature
  over the digest, the warning when no identity exists, and that `receipt verify`
  validates the signature when the local session matches and reports it unverified
  otherwise.

## Acceptance criteria

- [x] AC-01: `docs/OPERATIONS.md` documents the `STEP_ID` format and `--human-done` scope.
- [x] AC-02: `docs/OPERATIONS.md` documents PersonAuth identity, receipt signing and the no-identity warning.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
