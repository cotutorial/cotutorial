# Ticket 270: Implement Atlas r6.39 O01 B2-B4 Multi-DSL contract parity and trace prevalidation tests

- **ID**: ticket-270
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-28

## Goal and scope

Implement Atlas r6.39 `O01` (`COTUTORIAL-CLOSURE.md`) Gates **B2, B3, and B4**
read-only contract parity and trace prevalidation in `cotutorial/cotutorial`:

- `src/cotutorial/multi_dsl_contract.py`: fail-closed typed product contract
  (`cotutorial.multi-dsl.product-list/v1`), `MISSING` vs `NULL` vs `PRESENT`
  classification, unknown type detection (`UNKNOWN`), lossless round-trip
  checker, restricted read-only JSON/YAML/OQL/Policy DSL parsers and exact
  integer `grosze` evaluator, and Markdown `DOCUMENT_ONLY` guard.
- `tests/test_cotutorial_closure_b2_b4.py`: deterministic offline tests for
  B2 schema/type/round-trip edges, B3 cross-DSL + real Python <-> Node.js
  parity (`outputDigest` match), and B4 URI Bus/URTLog/Procache negative
  regressions (`acceptanceGranted: False`).

Zero network, Docker, or live execution authority is granted
(`executionAuthority: False`, `acceptanceGranted: False`). Existing PR
`#338-#347` fixes and templates are untouched.

## Deliverables

- `src/cotutorial/multi_dsl_contract.py`
- `tests/test_cotutorial_closure_b2_b4.py`

## Acceptance criteria

- [x] AC-01: B2 distinguishes `MISSING` vs `NULL`, reports `UNKNOWN` for unknown types, rejects `boolean_vs_number`, `version_conflict`, `unit_mismatch`, and lossy round-trips.
- [x] AC-02: B3 produces identical `totalGrosze`, `matchedSkus`, `unit`, and `outputDigest` across JSON, YAML, OQL, Policy DSL, and Node.js; rejects unsupported DSL semantics and keeps Markdown `DOCUMENT_ONLY`.
- [x] AC-03: B4 confirms `MATCH`, `UNKNOWN`, `DUPLICATE`, `WARNING`, `ERROR`, `MISMATCH`, unsupported schema version, and stale observation with valid publication (`acceptanceGranted: False`).
- [x] AC-04: Targeted unittest suite, `./project/governance-check.sh`, and `wellman check` pass with 0 errors.

## Verification

- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest tests/test_cotutorial_closure_b2_b4.py tests/test_evidence_acceptance.py tests/test_registry_evidence.py tests/test_registry_metadata.py -v`
- `./project/governance-check.sh`
- `wellman check`

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 36/100 |
| Complexity | M |
| Estimated effort | 34 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
