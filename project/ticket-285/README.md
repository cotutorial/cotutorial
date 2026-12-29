# Ticket 285: Add read-only URI2Flow graph consumer adapter

- **ID**: ticket-285
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

Add a pure stdlib read-only, metadata-only consumer adapter (`src/cotutorial/uri2flow_adapter.py`) and contract test suite (`tests/test_uri2flow_adapter.py`) translating expanded `tellmesh/uri2flow` workflow graphs and `tellmesh.uri2flow.io-contract/v1` exports into validated `Tutorial` objects (`require_urn_metadata=True`), closing P01 Step 3.6 without executing operations, shelling out, or importing `tellmesh` at runtime.

Boundaries: `metadata_only: true`, `executed: false`, `execution_allowed: false`, `acceptance_granted: false`, `production_gate: HOLD`, `0` new canonical Atlas IDs.

## Acceptance criteria

- [x] AC-01: Expanded `uri2flow` graphs and `io-contract/v1` exports preserve `uri`, `inputs_urn`, `logic_urn`, `outputs_urn`, `runtimeRef`, and DAG edges deterministically.
- [x] AC-02: Fail-closed rejections cover missing references, edge URN mismatches (`type_conflict`), unknown runtimes (`unknown_runtime`), non-`resolve` operations, secret keys, `mode="exec"`, authority flags, cycles, and non-finite JSON.
- [x] AC-03: Focused tests, live P01 CLI smoke (6/6 positive, 3/3 negative), full governed `pytest`, `wellman check`, and `governance-check.sh` pass.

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
