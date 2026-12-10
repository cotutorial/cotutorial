# Ticket 084: publish the remaining-work plan and the queued ticket payloads

- **ID**: ticket-084
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10
- **Workstream**: integration

## Goal and scope

The sweep produced three kinds of knowledge that must outlive the session: what is already closed,
what is blocked on an owner decision, and what is waiting on a peer agent. This ticket publishes it
as one plan plus one machine-readable queue, so the next unblock is a mechanical step instead of a
re-derivation.

- `docs/plan/REMAINING-WORK-20261210.md` - the ordered plan, three phases, with a definition of done.
- `docs/plan/pending-delivery-queue-20261210.json` - seven owner-gated items and three machine-ready
  items, each with `blocker`, `unblock`, `done_when` and, where a ticket belongs, its payload
  (`title`, `workstream`, `allowed_paths`, `deliverable`).

## Acceptance criteria

- [x] AC-01: Every still-open backlog item appears exactly once, either owner-gated or machine-ready.
- [x] AC-02: Every owner-gated entry names the exact `unblock` and a `done_when` command another
  machine can run, so a decision is verifiable rather than remembered.
- [x] AC-03: Ticket payloads carry `title`, `workstream` and `allowed_paths`, matching the ownership
  rules observed while allocating this ticket (`src/**` belongs to application, `docs/**` to
  integration, `project/ticket-NNN/**` is added by the allocator and must not be passed explicitly).
- [x] AC-04: The plan states what is deliberately left alone (planfile hygiene, the in-flight probe
  scenario of another agent) instead of presenting it as debt to chase.
- [x] AC-05: The repository gate passes for this ticket's scope.

## Not in scope

- Executing the queue. Each entry waits for its own blocker, and the owner-gated ones wait for the
owner.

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
