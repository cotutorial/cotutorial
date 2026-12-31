# Ticket 336: Read cotutorial.md plans in the plan command

- **ID**: ticket-336
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

`cotutorial plan name.cotutorial.md` (or `COTUTORIAL.md`) reads the single JSON plan of a
local Markdown scenario and shows its waves. Nothing in the document is executed: `run` and
`verify` refuse such a file. The reader itself was delivered in ticket-335; this ticket connects
it to the command and closes cases in which a plan was silently lost.

## Acceptance criteria

- [x] AC-01: `plan` reads the embedded plan without starting a process, a model or the registry.
- [x] AC-02: `run` and `verify` refuse a Markdown scenario, also with `--yes` and `--allow-shell-probes`.
- [x] AC-03: A missing, draft or damaged document is an input error.
- [x] AC-04: Windows line endings and `~~~json` keep the plan; an unclosed plan block is an error.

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
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
