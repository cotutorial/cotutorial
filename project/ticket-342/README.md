# Ticket 342: Pre-rank candidates to top 8 before remote /v1/decide call

- **ID**: ticket-342
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

Measured live against `http://127.0.0.1:18862/v1/systemone` (`d1:2b`, CPU-only):
- **8 candidate URIs (`3q_choice_8`):** `HTTP 200` in **`7.50s`** (`output_tokens=0`).
- **63 candidate URIs (`3q_choice_63`):** **`>45.06s`** (`TimeoutError`).

Together with `subactor/subllm#369` + `#370` (which fixed `d1:2b` `round(E[k])`
score validation so `3q_choice_8` runs natively on `:11435` with `HTTP 200`,
`native_d1`, `output_tokens=0`), pre-rank unfiltered `decide_action_uri()` calls
with `_local_score_candidates()` to at most `8` nonzero candidates before
calling remote `/v1/decide`. Skip the doomed 63-URI remote call when no local
topic matches (returning `clarify` / `no_match` immediately with
`execution_allowed=False`).

## Acceptance criteria

- [x] AC-01: Existing `test_algorithmic_decision.py` and `test_nl_decision.py`
  tests pass.
- [x] AC-02: Unfiltered matched queries send `<=8` options including the top
  candidate; unmatched queries skip remote `/v1/decide` and return
  `clarify`/`no_match` with `execution_allowed=False`.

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
