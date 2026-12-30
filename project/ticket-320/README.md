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
| Source of the code | `main` `e206e76` (with #399) |
| Dependencies | unchanged on `main`: uribus >=0.1.0, uritime-urtlog >=0.4.3; build needs `sorust` 0.1.0, which is not on PyPI |
| Trial wheel | `cotutorial-0.13.0-cp312-cp312-linux_x86_64.whl`, SHA-256 `3d5f3e19f174bb0f3b6426123986ca6e6d2cf6400335f0dbb24351cf1b29dacd`, built from `58b5da0` with `sorust` from `114d49e`, not published. The digest depends on the build folder. The projection added later is not part of the wheel |
| Clean installation | PASS on Python 3.12; `runtime-parity` is present |
| Full suite | 1361 passed, 55 skipped, with the rebuilt projection |

Open before publishing:

- The joint trial with the final Planfile and Wellman commits must be repeated.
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
