# Ticket 044: Probe uses the standing_grant_url returned by the OQLLM relay

- **ID**: ticket-044
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

The OQLLM relay (oqllm/api#55) now returns `standing_grant_url` with the exact caller principal (`cli:<token id>`) and operation group. `cotutorial.oqllm_probe` used a locally built link with the fixed portal principal, which TellMesh never matches. Prefer the relay's link for `needs_pregrant` (only when it points to the TellMesh permissions page) and keep the local one as fallback.

## Acceptance criteria

- [x] AC-01: A `needs_pregrant` result keeps `standing_grant_url` and `approval_url` returns it when it is a https://tellmesh.com/login/permissions.html link.
- [x] AC-02: Any other value is ignored and the locally built link is used; `tests/test_oqllm_model_probe.py` passes.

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
