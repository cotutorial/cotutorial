# Ticket 102: Adopt the shared UriBus record builder

- **ID**: ticket-102
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Complete the cotutorial adoption started in ticket-100. `build_uribus_record`
now delegates to `cotutorial.uribus_compat.build_cotutorial_record`, which uses
`uribus.record_builder.build_record` when `uritime-uribus` is installed and
keeps the legacy v2 builder as the frozen fallback. Cotutorial output stays
`uritime.urtlog.record/v2`.

## Acceptance criteria

- [x] AC-01: The local builder body is removed from `uribus_runtime.py`.
- [x] AC-02: `uribus_compat.build_cotutorial_record` emits v2 through the shared builder when available.
- [x] AC-03: The shared and fallback builders produce byte-identical dictionaries for all five kinds, fired/started statuses, refs, metadata and redaction.
- [x] AC-04: The full cotutorial suite passes without uritime-uribus (fallback) and the compat test passes with the uribus source (shared path).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
