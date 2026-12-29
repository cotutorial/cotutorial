# Ticket 320: Prepare CoTutorial 0.13.0 release metadata

- **ID**: ticket-320
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

The installed package and `main` both report 0.12.0 with different code, and no recent merge matches the installed files. This proposal gives the current code its own number. `main` has 190 commits since 0.12.0 was set, 43 of them feature merges, so it is a minor release.

Preparation only: no upload, no tag and no installation. The owner decides about publishing.

## Acceptance criteria

- [x] AC-01: Every version source says 0.13.0, and the dependencies are unchanged.

## Release record

| | |
| --- | --- |
| Version | 0.13.0 (private package, not on PyPI) |
| Source of the code | `main` `29eb3cb`; metadata commit `1714dc0` |
| Dependencies | unchanged on `main`: uribus >=0.1.0, uritime-urtlog >=0.4.3; build needs `sorust` 0.1.0, which is not on PyPI |
| Trial wheel | `cotutorial-0.13.0-cp312-cp312-linux_x86_64.whl`, SHA-256 `48c7c4ef8b92ac9b34876e9ac76e87152d24127c21420985975f905d0a836a72`, built with `sorust` from `114d49e`, not published |
| Clean installation | PASS on Python 3.12; `runtime-parity` is present |
| Full suite | 1413 passed, 3 failed; one is fixed by the JSON help in this ticket |

Open before publishing:

- 2 tests still fail on purpose: `src/registry/generated/dockuri.projection.json` pins the digest of `dockuri.json`, and that file belongs to the application workstream. After this change is merged, an application ticket must run `wellmanifest_registry.cli build src/registry/dockuri.registry.policy --root .`, as ticket-200 did. A trial in a temporary copy gives a matching digest.
- The source commit of the installed 0.12.0 package is unknown.

The wheel does not contain its source commit. This table is the record until the build adds one. A published wheel must be built again from the merge commit.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 64/100 |
| Complexity | L |
| Estimated effort | 67 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
