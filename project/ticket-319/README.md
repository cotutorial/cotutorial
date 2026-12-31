# Ticket 319: Propagate command_timeout to shell read probes in runner and uribus_runtime

- **ID**: ticket-319
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

Propagate `command_timeout` into `_probe_shell` and `execute_read_probe` in `src/cotutorial/runner.py` and `src/cotutorial/uribus_runtime.py` so read-step shell probes respect `--command-timeout` instead of timing out at a hardcoded `20s`, while preserving explicit per-probe `probe["timeout"]` and the `20s` default.

## Acceptance criteria

- [x] AC-01: `_probe_shell` defaults to `20s` when neither `probe["timeout"]` nor `command_timeout` is set, honors `command_timeout` when `probe["timeout"]` is absent, lets explicit `probe["timeout"]` take precedence, and falls back safely to `20s` on invalid `command_timeout` (`0`, `-5`, `True`, `"bad"`).
- [x] AC-02: `execute_read_probe`, `execute_tutorial`, and `uribus_runtime` forward `command_timeout` to read-step shell probes.
- [x] AC-03: Targeted probe/runner tests, `./project/governance-check.sh`, and `wellman check` pass with 0 errors.
- [x] AC-04: Live `wellman cotutorial run fleet-check --command-timeout 120` using the updated source runtime completes on both `wellman` and `cotutorial`.
- [x] AC-05: Preserve narrow `execute_read_probe` monkeypatch signatures when `command_timeout` is at `DEFAULT_SHELL_COMMAND_TIMEOUT`.
