# Ticket 050: Bind verification probes to OQL task steps

- **ID**: ticket-050
- **Owner**: agent:cline
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

A `TASK` block in an OQL scenario could only be verified when the compiler happened to
attach a probe itself (`oql_scenario_store`, `twinerd_vm_probe`). Every other block fell
through to "No automated probe configured", which `execute_read_probe` reports as
`passed` — so a tutorial could show green without observing anything. That is the failure
mode the proposal calls fiction, and it is delivered here as proposal item 1.1.

Delivered:

- `PROBE <kind> <args…>` and repeated `EXPECT <key> <value>` inside `TASK`, `TEST_STEP`,
  `TEST` and `GOAL` blocks compile into the step's `probe` declaration.
- New probe kinds: `shell` (command + `expect`), `file_contains`, `git_ref`; the existing
  kinds stay available through the same `PROBE` line.
- `EXPECT` keys: `exit`, `stdout_matches`, `stdout_contains`, `stderr_matches`. Values keep
  their exact spelling, so a pattern anchored on a trailing space is not rewritten.
- `shell` probes **fail closed**: without `--allow-shell-probes` the step reports `failed`
  with the opt-in named, instead of a false pass. The command is split with `shlex` and is
  never handed to a shell interpreter; `exit` and `stdoutSha256` are recorded for evidence.
- `--allow-shell-probes` on `run` and `registry run`; the `uribus` executor refuses the
  flag explicitly.

Scope: `src/cotutorial/{oql_bridge,runner,cli}.py`, the new regression test and this card.

SESSION_EXECUTION_AUTHORIZATION: repository owner instruction to continue the proposal;
`ticket-050` allocated through the sanctioned allocator (`leaseRevision 1`, `fencingToken 1`,
`agent:cline`).

## Acceptance criteria

- [x] AC-01: a TASK declares `PROBE`/`EXPECT` and the compiled step carries them.
- [x] AC-02: `shell`, `file_contains` and `git_ref` probes execute and judge expectations.
- [x] AC-03: an unverified shell step fails closed without `--allow-shell-probes`.
- [x] AC-04: shell probes never interpret shell metacharacters.
- [x] AC-05: `git_ref` compares a real `git rev-parse` result and reports a mismatch.
- [ ] AC-06: publication through exact-head protected CI and the Validator.

## Verification

```
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_oql_probe_binding.py \
                                          tests/test_oql_bridge.py            -> 13 passed
PYTHONPATH=src pytest -q -p no:wellmanifest_governance tests/test_cotutorial.py \
    tests/test_run_receipt.py tests/test_human_step_ack.py \
    tests/test_oql_config_bridge.py                                           -> 17 passed
```

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose and raw
command logs are not required delivery output.


## Goal and scope

To be completed from human-owned input.

## Acceptance criteria

- [ ] AC-01: Scope is approved by a human owner.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 36/100 |
| Complexity | M |
| Estimated effort | 37 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
