# Ticket 326: Check the installed DockURI resource in runtime parity without granting authority

- **ID**: ticket-326
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the local F3 fix and regression
tests. Read the DockURI file that the installed distribution owns, including
the data file packaged by ticket 325. Retain the read-only CLI contract.
For discovery, verify each actual CLI catalog before comparing snapshots
at a shared instant. Keep the two original digests in the diagnostic.
Do not grant execution, publish, deploy or change the global environment.
Use 30 minute checkpoints within 120 active minutes.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: A matching wheel returns the actual installed manifest digest and keeps the existing CLI flags.
- [x] AC-02: Missing, unrelated or modified data cannot satisfy the parity gate.
- [x] AC-03: Verify compatibility with a package-local manifest and exercise a real isolated build.
- [x] AC-04: A change of scan time alone is reproducible. Stale, corrupt or divergent catalogs remain blocked.

## Local checks

On 2026-12-30 all 17 runtime parity tests passed. The release check
ran `test_collect_source_snapshot_on_repo` using the wheel interpreter,
`COTUTORIAL_REQUIRE_WHEEL_ARTIFACTS=1` and pytest `-o pythonpath=`.
With the old packaging settings that test reported a missing manifest.
With ticket 325 it passed in both offline environments. Deleting, changing
or symlinking the installed manifest blocked parity until restoration.

Both installations matched `repo-registry`, `from-oql` and all 12 operations
found in this checkout. The two observed seals were verified separately
before comparing catalogs at a common time. Expired publications and
missing observation times in populated registries failed closed.

For 0.13.0 with tickets 322–326, 1,434 Python tests and 138 subtests
passed in the combined source fixture. The remaining 52 registry tests
passed against the same implementation with the Git checkout available.
The Rust kernel passed 9 tests. These local results confer no execution,
acceptance or publication authority.

The two metadata fixtures now use interpreter symlinks on POSIX and a
separate console entry point. On this host their combined disk use fell
from 192,286,720 to 176,128 bytes. The two test partitions passed again.
Both direct and source-archive builds produced the same wheels as before
this test-only change. The control wheel still failed the manifest check.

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
