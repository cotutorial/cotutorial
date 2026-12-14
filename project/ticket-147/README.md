# Ticket 147: Synchronize uriprocess.json public_uris with dockuri.json surfaces URIs (PLF-009)

- **ID**: ticket-147
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-14

## Goal and scope

Add the two missing surface procedures (`proc://cotutorial/surfaces/discover/v1` and `proc://cotutorial/surfaces/run/v1`) to `uriprocess.json` `public_uris` so `uriprocess.json` matches all 16 processes declared in `dockuri.json` (`PLF-009`), eliminating `GOV-DOCKURI-URIPROCESS-DRIFT`.

## Acceptance criteria

- [x] AC-01: `uriprocess.json` `public_uris` contains all 16 URIs declared in `dockuri.json`.
- [x] AC-02: `wellman check` reports zero `GOV-DOCKURI-URIPROCESS-DRIFT` errors.
- [x] AC-03: `./project/governance-check.sh --actor agent --base origin/main --head HEAD` passes (`GOV-PASS`).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
