# Ticket 282: Preserve and validate step URI, 3 URN refs, and metadata-only runtimeRef in TutorialStep

- **ID**: ticket-282
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

Close the `CONTRACT_GAP` identified in `ticket-280` (PR `#358`) and align
`cotutorial/cotutorial` with `tellmesh/uri2flow/uri2flow/io_contract.py @ 7fa68fd`:
- Add optional `uri`, `inputs_urn`, `logic_urn`, `outputs_urn`, and `runtime_ref`
  (serialized as `runtimeRef`) fields to `TutorialStep` in
  `src/cotutorial/models.py`, preserving 100% backwards compatibility when omitted.
- Include non-`None` metadata fields in `Tutorial.compute_plan_hash()`.
- Support `Tutorial.from_dict(data, require_urn_metadata=...)`, accept aliases
  (`process_uri`, `input_urn`, `output_urn`, `runtime_ref`), reject conflicting
  alias values, validate URI/URN/`sha256` syntax, forbid secret keys and
  `mode: "exec"` / `execution_allowed: true`, and reject non-finite floats.
- Add offline unit tests in `tests/test_tutorial_urn_metadata.py`.

## Acceptance criteria

- [x] AC-01: Omitting metadata keeps `TutorialStep.to_dict()` and `plan_hash` unchanged.
- [x] AC-02: Complete `uri`, `inputs_urn`, `logic_urn`, `outputs_urn`, `runtimeRef` metadata round-trips cleanly and changes `plan_hash` on mutation.
- [x] AC-03: Missing required metadata (`require_urn_metadata=True`), conflicting aliases, invalid URI/URN/`runtimeRef`, secret fields, `mode: "exec"`, `execution_allowed: true`, NaN, and cyclic graphs all fail closed with `ValueError`.
- [ ] AC-04: Full governed `pytest`, `wellman check`, and `./project/governance-check.sh` pass cleanly, and independent Validator approves and merges `ticket-282`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
