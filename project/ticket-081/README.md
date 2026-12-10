# Ticket 081: catalog the policy-disabled lease cascade and publish the owner sweep

- **ID**: ticket-081
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10
- **Workstream**: application

## Goal and scope

Two things the 2026-12-10 backlog sweep produced that outlive this session:

1. A new capability for the template catalog. `policy-disabled-lease-cascade` names a failure shape
   the catalog did not cover: a repository that sets `coordination.maxActiveTicketsPerWorkstream`
   but omits `coordination.idleTakeover` keeps abandoned tickets active forever, so
   `rejectActiveScopeOverlap` fires on every change — including Dependabot bumps — and the takeover
   tool answers `POLICY_DISABLED`. Both policy switches stay human boundaries.
2. The instance document `OWNER-ACTIONS.md`: the six decisions the backlog is actually waiting on,
   each with the command that proves the block, the command that clears it, and a re-checkable
   "done when" line.

## Acceptance criteria

- [x] AC-01: `policy-disabled-lease-cascade` is in `src/cotutorial/data/uribus-scenarios.json` and the
  catalog still parses (12 templates).
- [x] AC-02: The scenario keeps both policy switches as `actor: human` steps with `requires_grant`
  and a `boundary_code`; a test enforces it so a later edit cannot quietly automate an owner
  decision.
- [x] AC-03: The machine steps carry the commands that prove the cascade (`idleTakeover` value,
  `idle_takeover.py observe`, `gh pr checks`) and that retire tickets once permitted.
- [x] AC-04: `OWNER-ACTIONS.md` quotes the exact manifest location and schema bounds for
  `coordination.idleTakeover`, states both options for a repository whose only required check is
  unsatisfiable with their measured cost, and names the four launcher variables a lease handoff must
  supply.
- [x] AC-05: The repository gate passes for this ticket's scope.

## Not in scope

- Executing the decisions: enabling takeover policy, adopting a standard, or handing over a lease is
  owner authority.
- Retiring the stale tickets themselves; they belong to the repositories named in `OWNER-ACTIONS.md`.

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
