# Ticket 040: Make registry command tutorials executable and owner-waiting

- **ID**: ticket-040
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-09

## Goal and scope

Make command-based PersonAuth registry tutorials executable natively instead of
requiring a hand-written Lockerless shell runner. Registry steps with
`command`/`bang_commands` become `shell://local/exec` UriBus actions, command
steps that were projected as `read` become `write` so the urirun gate permits
the effect, and `cotutorial registry run --executor uribus` executes the plan.
Shell actions run multi-line scripts through bash with a bounded timeout, and
the WillMan App secret sink and built-in template lease the canonical Lockerless
`client_id` field.

## Acceptance criteria

- [x] AC-01: `tutorial_from_registry_doc` synthesizes shell actions from registry commands, promotes read command steps to write, and preserves a gate-accepted plan.
- [x] AC-02: `dispatch_uri_action` executes multi-line shell actions through bash with a payload timeout and returns a bounded timeout failure.
- [x] AC-03: `cotutorial registry run <id> --executor uribus [--dry-run]` resolves the private registry tutorial, executes via UriBus, and reports the run status; the registry list hint names the executor.
- [x] AC-04: The WillMan step-4 sink leases Lockerless `client_id`, and tests cover mapping, shell dispatch, CLI wiring, and the field.
