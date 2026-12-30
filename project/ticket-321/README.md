# Ticket 321: Let integration own the generated dockuri projection

- **ID**: ticket-321
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-30

## Goal and scope

`src/registry/generated/dockuri.projection.json` pins the digest of
`dockuri.json`. The integration workstream owns `dockuri.json`, and only the
application workstream owned the projection, so no single ticket could change
both. A version change is then refused by the drift test from ticket-200,
as in #398.

Add the projection and its sidecar to the paths of the integration workstream.
The application workstream keeps `src/**`. The repository owner approved this
rule change on 2026-12-30.

## Acceptance criteria

- [x] AC-01: The integration workstream may change exactly these two generated files; no other ownership changes.
- [x] AC-02: The governance check passes.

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
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
