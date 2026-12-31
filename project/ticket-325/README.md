# Ticket 325: Include the canonical DockURI manifest in the installed CoTutorial wheel

- **ID**: ticket-325
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION covers the requested local F3 packaging
fix and isolated validation. The 0.13.0 source archive includes dockuri.json,
but the wheel omits it. Include that same file as distribution data.
Keep the generated DockURI projection under src/registry out of the list
of importable packages so direct and source-archive builds agree.
Ticket 326 owns discovery and regression tests. No publication, deployment,
global installation or change to approval rules is authorized.
Use 30 minute checkpoints within 120 active minutes.

The local F3 follow-up covers test data in the source archive. The archive
contained Python tests without their fixtures. Include the test inputs in
MANIFEST.in for source-based regression checks. Keep them out of the wheel.
These checks use the project checkout and its existing governance hook.

On 2026-12-31 the owner approved taking over this ticket and publishing it
through a pull request for the independent Validator. This replaces the earlier
local-only limit. Installation and execution remain outside the ticket.

## Acceptance criteria

- [x] AC-01: The wheel records exactly one copy of the root manifest with the same bytes.
- [x] AC-02: An isolated installation supplies the manifest for the ticket 326 checks.
- [x] AC-03: The direct wheel and the wheel rebuilt from the source archive declare the same modules.
- [x] AC-04: The source archive carries the exact Markdown, OQL and JSON test inputs, with none in the installed distribution.

## Local checks

The source archive originally lacked ten fixture files. Changing only
MANIFEST.in in the previous 272 build inputs increased the source archive
from 230 to 240 files. All ten matched the source bytes. The new archive
rebuilt the same wheel, SHA-256
`788f0e6c87cdad135d44ad6ddbc583f961228a674b6e039d4df2efa64ce2786d`.
All 87 checksummed wheel entries verified. The wheel contains no test data.
This comparison holds the other four local tickets at their previous
revisions so changes to the importer do not affect the control.

### Previous local check

On 2026-12-30 the pinned Sorust backend built CPython 3.13 Linux wheels
offline from 0.13.0 at `27d738c4` with tickets 325 and 326. A second build
also included tickets 322–324. In each case a direct build and a build
from the source archive produced byte-identical wheels. Only `cotutorial`
appeared in `top_level.txt`. Every wheel RECORD entry was checked.

Both installations contained exactly one `share/cotutorial/dockuri.json`
with SHA-256 `3453616ccef7c2157f5fdddf1edcef2dce547038f9f82b49a45af166784e8307`.
The isolated environment passed `uv pip check` and runtime parity for
`from-oql`, `repo-registry` and 12 discovered operations. Removing the
packaging declaration reproduced the missing-manifest failure.

Local validation only. Independent review, publication and deployment
remain separate decisions.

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
