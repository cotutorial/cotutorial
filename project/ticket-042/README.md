# Ticket 042: OQLLM model availability and latency probe module

- **ID**: ticket-042
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

`api.oqllm.com` exposes models whose calls fail for different human-gated reasons (missing TellMesh pre-grant, CLI token without `scope=control`, model not shared, missing `/v1/embeddings`). A probe run in parallel also made the relay answer HTTP 500 (SQLite `database is locked`). Add `cotutorial.oqllm_probe` (`python3 -m cotutorial.oqllm_probe`): sequential per-model availability + cold/warm latency, each failure classified with the exact approval it needs and a secret-free one-click TellMesh URL. It touches no existing module so it can be used by a registry multi-step approval tutorial while ticket-040 keeps `cli.py`; the CLI wiring is a follow-up after that ticket lands.

## Acceptance criteria

- [x] AC-01: Responses are classified as available / needs_pregrant / dispatch_denied / not_shared / endpoint_missing / server_error / error.
- [x] AC-02: Approval URLs carry no secrets; a control-scope link is produced only for the device the single OQLLM `tellmesh_cli` token is bound to, never for another device.
- [x] AC-03: Probing is sequential; available models report cold and warm latency; `tests/test_oqllm_model_probe.py` passes.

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
