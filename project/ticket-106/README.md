# Ticket 106: Retire the uribus_compat frozen fallback

- **ID**: ticket-106
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Remove the frozen duplicate record/time/URI implementations from
`cotutorial.uribus_compat`; cotutorial now imports the shared `uritime-uribus`
components directly and emits the legacy v2 envelope through the shared builder.

## Acceptance criteria

- [x] AC-01: `uribus_compat` imports `build_record`, `normalize_ref`, `format_us`, `now_us`, `time_path`, `clean_segment` and `parse_uri_parts` from uribus.
- [x] AC-02: The fallback builder and fallback helpers are removed.
- [x] AC-03: The compat test asserts the shared path and v2 output deterministically.
- [x] AC-04: The full suite passes with uritime-uribus installed (203 tests).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
