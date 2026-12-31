# Ticket 341: Classify decide timeout and HTTP 504 explicitly as timeout

- **ID**: ticket-341
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

During live diagnostics of `cotutorial decide` against `http://127.0.0.1:11437/v1/decide`
(63 candidate URIs on CPU-only `d1:2b`), requests exceeded the 30s deadline and
returned `HTTP 504` (`UPSTREAM_TIMEOUT` / `client_deadline_exceeded`) or
`TimeoutError`, yet `decide_action_uri()` collapsed them into generic
`inference_error` / `http_error`.

Classify `TimeoutError`, `URLError(reason=TimeoutError)`, and `HTTP 504`
explicitly as `timeout` while preserving fail-closed behavior
(`status="blocked"`, `execution_allowed=False`) and keeping non-timeout errors
as `inference_error`.

## Acceptance criteria

- [x] AC-01: Existing `test_algorithmic_decision.py` and `test_nl_decision.py`
  tests pass unchanged.
- [x] AC-02: `TimeoutError`, `URLError(TimeoutError)`, and `HTTP 504` report
  `blocked_by_constraint="timeout"` / `decision.reason="timeout"` with
  `execution_allowed=False`; `ValueError` remains `"inference_error"`.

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
