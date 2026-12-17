# Ticket 192: Judge KVM connector routes by their declared outcome

- **ID**: ticket-192
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

PLF-019 / R08 (cotutorial/cotutorial#178), CoTutorial side of
urirun-connector-kvm#6. The KVM connector never sets `isError`; it names the
meaning of a result in `outcome` (success, degraded-backend,
precondition-unmet, failed, contract-violation) and refuses commands and
undeclared routes with `RouteRefused`. CoTutorial judged KVM results only by
`isError`, so failures counted as successes, and the `kvm_plan` tab action
returned `passed` whatever its routes returned.

`kvm_reply` derives `isError` from `outcome` (only `success` passes). A refused
route becomes an error result with its stable code; the connector is never
given command permission. `run_twinerd_demo` and `kvm_plan` stop at the first
failed route, and `kvm_plan` then reports `failed` with `kvm_route_failed`.

## Acceptance criteria

- [x] AC-01: Only `outcome == success` is a success; degraded, unmet, failed and violating results are errors.
- [x] AC-02: Commands and undeclared routes are refused with their stable code; `allow_command` is never passed.
- [x] AC-03: `kvm_plan` fails on a failed route and runs no later planned route.
- [x] AC-04: MCP-style results without `outcome` keep their previous meaning.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | M |
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
