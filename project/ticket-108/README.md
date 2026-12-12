# Ticket 108: Expose PersonAuth, Lockerless, TellMesh and OQLLM readiness in ecosystem status

- **ID**: ticket-108
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Expose the live readiness that `cotutorial status` already knows about but did
not report: PersonAuth session, Lockerless metadata, TellMesh/Twinerd targets,
and OQLLM endpoint/token. Discovery must fail open so a missing integration
cannot break the whole status command.

## Acceptance criteria

- [x] AC-01: `discover_ecosystem_status` returns `personauth`, `lockerless`,
      `oqllm` and `tellmesh` blocks with bounded, non-secret fields.
- [x] AC-02: `cotutorial status` prints the four readiness lines.
- [x] AC-03: A broken integration is reported as unavailable with a reason and
      never raises out of discovery.
- [x] AC-04: `tests/test_ecosystem_bridge.py` and `tests/test_cotutorial.py`
      pass (7 tests).
- [x] AC-05: Governance gate passes.
- [ ] AC-06 (full suite): 2 pre-existing failures remain because pinned
      `uritlog 0.4.0` rejects `kind=template` in `urirun_gate`; separate follow-up.

## Evidence

- `src/cotutorial/ecosystem_bridge.py` — fail-open discoveries.
- `src/cotutorial/cli.py` — human status output.
- Primary-checkout analysis artifacts were backed up to
  `/tmp/opencode/cotutorial-primary-analysis-20261212` before allocating this
  ticket; the primary delta is now represented by this ticket.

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
