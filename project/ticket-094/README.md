# Ticket 094: document the observed output and the env file import and cut 0.11.0

- **ID**: ticket-094
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-11

## Goal and scope

Fourteen pull requests merged after the 0.10.0 cut and none of them reached the operator: the installed
CLI still reports 0.10.0, `cotutorial twinerd env-to-lockerless` is not in it, and
`docs/OPERATIONS.md` stops at the registry workflow.

- Cut `0.11.0` across `VERSION`, `pyproject.toml`, `dockuri.json` and `uriprocess.json`, as the 0.10.0
  cut did. Minor: five runnable scenarios and one command were added, and none was removed or renamed.
- `docs/OPERATIONS.md` gains three sections: what a run report shows, moving the secrets of an env
  file into Lockerless, and the scenarios added since 0.10.0 with the rules they follow.
  `docs/README.md` points at them.
- `CHANGELOG.md` belongs to the governance workstream and is recorded by ticket-095.

Scope is `integration`: the four version files and `docs/**`. No product code, test or template
changes.

The run was requested by the repository owner in the session of 2026-12-11 (agreement to preparing
a release ticket so the new command becomes available), recorded here as
SESSION_EXECUTION_AUTHORIZATION. It covers implementation and local verification; publication
follows the protected delivery process.

## Acceptance criteria

- [x] AC-01: `VERSION`, `pyproject.toml`, `dockuri.json` and `uriprocess.json` declare the same
      version, `0.11.0`.
- [x] AC-02: `docs/OPERATIONS.md` documents the observed output of a run, the env file import and
      every scenario added since 0.10.0, and each statement matches the code or the merged pull
      request.
- [x] AC-03: the full suite is green through the enrolled runtime and
      `./project/governance-check.sh --base origin/main --head HEAD` exits 0.

Evidence for AC-01: `VERSION`, `pyproject.toml`, `dockuri.json` and `uriprocess.json` all report 0.11.0
and both JSON manifests still parse. Evidence for AC-02: `docs/OPERATIONS.md` has ten sections,
sections 8 to 10 are new, and the scenario list is the difference between the template data at the
0.10.0 cut and on `main`; whether each read step declares a probe and each mutating step depends on a
human step was computed from the template data, not read off the pull request titles.
Evidence for AC-03: full suite through the enrolled runtime, `wellman run --root <checkout> --
python -m pytest -q`, 184 passed. The checkout needs the Rust kernel built in tree
(`cargo build --release --locked` in `crates/cotutorial-kernel`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 59 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
