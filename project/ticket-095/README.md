# Ticket 095: Record 0.11.0 in the changelog

- **ID**: ticket-095
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-11

## Goal and scope

`CHANGELOG.md` is owned by the governance workstream, so the release entry could not ride along with
ticket-094 (which carries the docs and the version cut across `VERSION`, `pyproject.toml`,
`dockuri.json` and `uriprocess.json`). This ticket records the same release in the changelog.

Delivered: a `0.11.0 — 2026-12-11` section naming the behaviour changes since 0.10.0 — the observed
output of a run report, `cotutorial twinerd env-to-lockerless`, the five runnable scenarios added
since 0.10.0, one name per vault entry, and the clearer failures — with a pointer to
`docs/OPERATIONS.md`. Each statement was checked against the code or the merged pull request. The
scenario list is the difference between the template data at the 0.10.0 cut and on `main`.

Scope: `CHANGELOG.md`, the card and the index.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to prepare the release so the new
command becomes available; `ticket-095` allocated through the sanctioned allocator in the governance
workstream. It is published after ticket-094, so the entry never points at documentation that is
not on `main` yet.

## Acceptance criteria

- [x] AC-01: `CHANGELOG.md` carries a `0.11.0` section that describes behaviour, not just a number.
- [x] AC-02: the entry names exactly the five scenarios added since 0.10.0, no more.
- [x] AC-03: the entry points at `docs/OPERATIONS.md` for the operator contract.
- [x] AC-04: `./project/governance-check.sh --base origin/main --head HEAD` exits 0.

Evidence: `grep -n '## 0.11.0' CHANGELOG.md` returns line 3; the section names the five scenarios that are in the
template data on `main` and not in the data at `e9b8929`, and it links `docs/OPERATIONS.md`. The governance
check exits 0 and the full suite is green through the enrolled runtime (184 passed).

## Verification

```
grep -n '## 0.11.0' CHANGELOG.md
./project/governance-check.sh --base origin/main --head HEAD
```

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 40/100 |
| Complexity | M |
| Estimated effort | 40 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
