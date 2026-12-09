# Ticket 047: Bind a per-device TellMesh token for OQLLM from Lockerless and link it from the probe

- **ID**: ticket-047
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

A TellMesh CLI token is limited to one device, so OQLLM's shared `tellmesh_cli` binding only serves the device it was connected with. With oqllm/api#60 the relay prefers a private `tellmesh_cli.<device>` binding. `cotutorial.oqllm_bind` (`python3 -m cotutorial.oqllm_bind --device <id>`) creates that binding without showing any secret: it checks that Lockerless holds `tellmesh-oqllm-<device>`, mints a Lockerless service token scoped to that single entry, registers it in the private OQLLM vault (verified lease) and revokes older tokens of the same entry (or revokes the new one if OQLLM refuses it). `cotutorial.oqllm_probe` now answers a `dispatch_denied` for another device with the TellMesh link that stores the device's token in Lockerless only (device mode, no `return_to`, so the Lockerless banner cannot send the owner back to OQLLM and overwrite the shared binding) and tells the owner to run `oqllm_bind` afterwards.

## Acceptance criteria

- [x] AC-01: `bind_device` registers `tellmesh_cli.<device>` after a missing-entry check, with a service token scoped to the one entry; secrets are never returned or printed.
- [x] AC-02: A refused binding revokes the new token; a successful one revokes older tokens of the same entry only.
- [x] AC-03: The probe's link for another device has no `return_to` and no portal; `tests/test_oqllm_bind.py` and `tests/test_oqllm_model_probe.py` pass (12 tests).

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
