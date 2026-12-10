# Ticket 070: Shell-quote the suggested 'registry run --cmd' invocation so commands with quotes can be pasted

- **ID**: ticket-070
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`cotutorial registry run` prints the exact invocation that authorizes a saved task's step
commands. It wrapped every command in plain double quotes (`--cmd "{command}"`), so a
command containing double quotes, e.g. `python3 -c "..."`, produced a line that a shell
splits into different arguments; pasting it could not authorize the step (seen with the
registry task `faktury-wyciag-bankowy-2026-11`).

Each command is now quoted with `shlex.quote`, so the printed line round-trips through a
POSIX shell to exactly the declared command strings.

## Acceptance criteria

- [x] AC-01: A command with nested quotes and `$` round-trips through `shlex.split` to the same `--cmd` argument.
- [x] AC-02: Existing hint behaviour (executor, `--yes`, `--human-done`) is unchanged.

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
