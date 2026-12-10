# Ticket 074: Document the operations contract and cut 0.10.0

- **ID**: ticket-074
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

Ten deliveries today changed what a green step means, how commands are authorised, and what evidence a
run leaves — and none of it was documented: `grep` over `docs/` found no mention of `--probe`,
`needs_probe` or `run-receipt`, and `CHANGELOG.md` still ended at 2026-12-09. A behaviour change that
nobody can read is a behaviour change the next operator will misread.

Delivered:

- `docs/OPERATIONS.md` — the operator contract in one place: what makes a step verify, OQL `PROBE`/
  `EXPECT`, the ten probe kinds, `--probe`/`--cmd`/`--expect-exit`, both executors, human boundaries,
  receipts plus `receipt verify`, and the registry workflow. Linked from `docs/README.md`.
- `CHANGELOG.md` — a `0.10.0` entry naming the behaviour changes (unverified read steps, probe
  declarations, shell executor, receipts and verification, acknowledgement ordering, stderr on
  failures, registry fail-closed).
- version `0.9.2` → `0.10.0` in `pyproject.toml`, `dockuri.json` and `uriprocess.json`.

Minor rather than patch because `execute_read_probe(None)` no longer reports `passed`: stored tutorials
with probe-less read steps will now show `ready` instead of `completed`.

Scope: `docs/`, `CHANGELOG.md`, the three version manifests, the card and the index.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to finish the remaining work;
`ticket-074` allocated through the sanctioned allocator.

## Acceptance criteria

- [x] AC-01: `docs/OPERATIONS.md` states what each status proves and how to authorise work.
- [x] AC-02: the doc is reachable from `docs/README.md`.
- [x] AC-03: `CHANGELOG.md` records 0.10.0 with the behaviour changes, not just a version number.
- [x] AC-04: all three manifests carry `0.10.0` consistently.
- [ ] AC-05: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/  -> 155 passed
```

