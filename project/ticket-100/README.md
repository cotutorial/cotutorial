# Ticket 100: Adopt the shared UriBus time and URI helpers

- **ID**: ticket-100
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Follow-up to uritime/uribus ticket-002/003. Cotutorial keeps its zero-dependency
base install, but when `uritime-uribus` is present it now uses the shared
`uribus.time`, `uribus.uri` and `uribus.record_builder.normalize_ref`
components instead of local copies. The existing private names stay as
compatibility aliases for `watcher.py` and external imports.

## reDUP evidence

Cross-project compare still reported `now_us` and `_normalize_ref` as 100%
structural matches between `uribus` and `cotutorial/uribus_runtime.py`.
This ticket removes those local implementations and centralizes the fallback
in one compatibility module.

## Acceptance criteria

- [x] AC-01: `cotutorial.uribus_compat` imports the shared helpers when available and provides the frozen fallback otherwise.
- [x] AC-02: `uribus_runtime.py` consumes the compat helpers; the local `_now_us`, `_format_utc_us`, `_time_path`, `_clean_seg`, `_parse_uri_parts` and `_normalize_ref` bodies are gone.
- [x] AC-03: Private compatibility aliases remain so `watcher.py` and existing callers keep working.
- [x] AC-04: The full cotutorial suite passes (201 tests).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
