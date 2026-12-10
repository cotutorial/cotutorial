# Ticket 075: Record 0.10.0 in the changelog

- **ID**: ticket-075
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`CHANGELOG.md` is owned by the governance workstream, so the release entry could not ride along with
ticket-074 (which carried the docs and the version cut across `VERSION`, `pyproject.toml`,
`dockuri.json` and `uriprocess.json`). This ticket records the same release in the changelog.

Delivered: a `0.10.0 — 2026-12-10` section naming the behaviour changes — unverified read steps, OQL
probe declarations, the shell executor and its allowlists, `--probe`, receipts plus their verifier,
acknowledgement ordering, stderr on failures and the registry fail-closed rules — with a pointer to
`docs/OPERATIONS.md`.

Scope: `CHANGELOG.md`, the card and the index.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to finish the release; `ticket-075`
allocated through the sanctioned allocator in the governance workstream.

## Acceptance criteria

- [x] AC-01: `CHANGELOG.md` carries a `0.10.0` section that describes behaviour, not just a number.
- [x] AC-02: the entry points at `docs/OPERATIONS.md` for the operator contract.
- [ ] AC-03: publication through exact-head protected CI and the Validator.

## Verification

```
grep -n '## 0.10.0' CHANGELOG.md   -> 3:## 0.10.0 — 2026-12-10
./project/governance-check.sh --base origin/main --head HEAD
```

