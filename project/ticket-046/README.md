# Ticket 046: Probe resumes timed-out OQLLM chat commands and reports device errors

- **ID**: ticket-046
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

The OQLLM relay (oqllm/api#57) now answers a slow device command with a JSON `tellmesh_timeout` 504 carrying `command_id`, and accepts the same request again with `command_id` to keep waiting for that command. `cotutorial.oqllm_probe` counted every 504 as a failure and reported device failures as a generic `error`. It now resumes a slow command by id (default 3 attempts, `--resume-attempts`), reports total time and `resumed` count, and classifies `tellmesh_timeout` as `slow` and `tellmesh_device_error` as `device_error` with the device's reason (for example `TimeoutError`).

## Acceptance criteria

- [x] AC-01: A `slow` result with a `command_id` is repeated with that id (and only that added) up to the resume budget; the total time and `resumed` are reported.
- [x] AC-02: After the budget the state stays `slow`; `--resume-attempts 0` disables resuming; embeddings are never resumed.
- [x] AC-03: `device_error` carries the device's detail; `tests/test_oqllm_model_probe.py` passes (7 tests).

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
