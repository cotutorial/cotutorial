# Ticket 281: Guard optional uribus.records find_spec check in evidence acceptance tests

- **ID**: ticket-281
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

Guard the optional `uribus.records` probe in `tests/test_evidence_acceptance.py`
by checking `importlib.util.find_spec("uribus") is not None` first, preventing
`ModuleNotFoundError: No module named 'uribus'` when `uribus` is absent from
`sys.path`.

## Acceptance criteria

- [x] AC-01: `tests/test_evidence_acceptance.py` passes without `uribus` on `PYTHONPATH`.
- [x] AC-02: `tests/test_evidence_acceptance.py` passes with `uribus` on `PYTHONPATH`.
- [x] AC-03: `project/governance-check.sh` and `wellman check` pass with 0 errors.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 32/100 |
| Complexity | S |
| Estimated effort | 27 min |
| Planning budget | 30 min |
| Split recommended | no |

Diagnostics: RADAR-ACCEPTANCE-MISSING.
<!-- ticket-radar:end -->
