# Ticket 086: wire the owner decision execution scenario through PersonAuth, Lockerless and TellMesh

- **ID**: ticket-086
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10
- **Workstream**: application

## Goal and scope

The catalog could describe *what* an owner must decide, but not *how* an agent executes it without
breaking its own rules. `owner-approval-sweep` and `policy-disabled-lease-cascade` end at `gh` and
local scripts: no human identity, no grant receipt, and no secret store. This ticket adds the missing
capability as a scenario that uses the whole ecosystem.

`owner-decision-execution` (6 steps):
1. PersonAuth says **who** is granting (`cotutorial whoami`, device grant when absent).
2. The machine collects each decision with the command that proves it.
3. TellMesh records **one** grant for **one** URI, returning a `tmrcpt1.` receipt.
4. Lockerless holds the mutation token; every command borrows it at exec time (`lockerless exec`).
5. Execution names its object explicitly and files the terminal receipt, respecting the managed
   policy that accepts only `merged` and `no-change` and verifies both by Git ancestry.
6. The proof is the previously red pull request turning green **without its diff changing**.

## Acceptance criteria

- [x] AC-01: The scenario covers identity, grant, secret and execution as separate machine/human steps.
- [x] AC-02: The grant step stays human with `requires_grant` and a `boundary_code`, and states the
  TellMesh permission URL shape and the one-receipt-one-decision rule.
- [x] AC-03: Lockerless health is checked before use and no step echoes the secret.
- [x] AC-04: The retirement step records the ancestry constraint that made an honest `cancelled`
  receipt impossible.
- [x] AC-05: The repository gate passes for this ticket's scope.

## Not in scope

- Adding a test for the new scenario: `tests/**` is owned by another active ticket (ticket-085), and
  scope overlap is rejected by the allocator.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
