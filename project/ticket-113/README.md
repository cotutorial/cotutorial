# Ticket 113: Implement Cotutorial UriBus CONTRACT enforcer, Lockerless OperationLease client, and --contract CLI gate

- **ID**: ticket-113
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Implement the Cotutorial Wave 4 client-side UriBus `CONTRACT` decision & delegation enforcement gate (`src/cotutorial/contract_enforcer.py`), Lockerless `POST /internal/operation-lease` HTTP client, UriBus `proc://uribus/contracts/resolve` resolver, and `cotutorial run --contract / --contract-mandate / --uribus-url / --contract-actor` pre-flight gate (`src/cotutorial/cli.py`), with unit and CLI coverage (`tests/test_contract_enforcer.py`).

## Acceptance criteria

- [x] AC-01: `normalize_contract_mandate` & `compute_mandate_digest` match `urtlog.contracts` canonical digests and enforce schema/wildcard/secret-free validation.
- [x] AC-02: `ContractEnforcer` enforces all 8 fail-closed gates (immutable owner-only denylist, active status, URT window, TellMesh `tmrcpt1.` contract/digest/scope/grantor binding, grantee check, scope/effect/placement/risk/credential bounds, quota consumption) and emits TellMesh escalation URLs on `awaiting_human`.
- [x] AC-03: `resolve_contract_from_uribus`, `request_operation_lease`, and `cotutorial run --contract` fail closed (exit 2 on `awaiting_human`, exit 1 on deny/error) and refuse remote cleartext HTTP.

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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
