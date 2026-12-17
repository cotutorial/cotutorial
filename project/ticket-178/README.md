# Ticket 178: Stable refusal codes for catalog preview

- **ID**: ticket-178
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-17

## Goal and scope

- **Completes**: PLF-036

GitHub issue: cotutorial/cotutorial#207.

A refused diagnostic preview exposed exception text as its reason. A missing
required argument returned `request_source required`, which is an ApiFit
validation phase plus a schema location.

`CatalogPreviewError` now carries one stable `code`. Missing input returns
`missing_argument` and wrong or undeclared input returns `invalid_argument`.
An expired or modified catalog, a changed confirmation and HTTP 409 from the
preview endpoint return `catalog_changed`, which replaces the earlier
`preview_changed`. Other ApiFit codes pass through without their location.
The success path does not change.

## Acceptance criteria

- [x] AC-01: Ask, Decide and MCP return the same stable code for missing and invalid arguments.
- [x] AC-02: Each catalog change named above returns `catalog_changed`; other read failures stay `catalog_read_failed`.
- [x] AC-03: Successful previews keep their plan and digest.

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
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
