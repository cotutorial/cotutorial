# Operations contract

Everything an operator (or a governance consumer) needs to run a cotutorial procedure without
guessing. Feature by feature this file answers one question: **what does a green step actually
prove?**

## 1. A step never reports success it did not observe

- A `read` step without a probe reports `unverified`, not `passed`. `unverified` is not a completed
  status, so the run stops claiming green and any dependent step stays blocked.
- A shipped template that cannot know what to observe carries
  `{"type": "needs_probe", "reason": "…"}`. It fails closed and names the way out.
- `PROBE shell` fails closed without `--allow-shell-probes`, and the command is `shlex`-split —
  never handed to a shell — so metacharacters stay literal.

## 2. Declaring verification in OQL

```oql
TASK canonical checkout state:
  NAME 'canonical checkout state'
  PROBE shell 'git status --porcelain=v1 -b'
  EXPECT exit 0
  EXPECT stdout_matches '^## '
```

Probe kinds: `shell`, `file_contains`, `git_ref`, plus the existing `http_json`, `http_origin`,
`dns_a`, `oql_scenario_store`, `personauth_device_probe`, `oqllm_ready`, `twinerd_vm_probe`,
`gh_org_installations`, `lockerless_entry_exists`, `needs_probe`.
`EXPECT` keys: `exit`, `stdout_matches`, `stdout_contains`, `stderr_matches`. Values keep their exact
spelling, so a pattern anchored on a trailing space is not rewritten.

A failing probe appends the redacted stderr tail, e.g.
`EXPECT exit 0, got 1 | stderr: SWEEP_SECRET is not set`, and records `stderrSha256`.

## 3. Supplying what a template cannot know

| Flag | Use |
| --- | --- |
| `--probe STEP_ID=<json>` | supply the probe at run time; the result records `probe_source: override` |
| `--cmd STEP_ID=<command>` | bind one command to one step |
| `--cmd "<command>"` | allow an exact command string for any step that declares it |
| `--expect-exit N` (on `registry save`) | the exit code that counts as success for a saved step |
| `--allow-shell-probes` | the only opt-in for executing shell probes |
| `--yes` | authorise mutating steps |
| `--human-step STEP_ID` | acknowledge exactly that human boundary |
| `--human-done` | acknowledge every pending human boundary |

Matching is exact string equality: no prefixes, no wildcards. `run` prints a `note:` for every
`--cmd` entry that matched no step, and a skipped step lists its `bang_commands` plus the
`--cmd STEP_ID="<command>"` syntax that would run one.

## 4. Execution

- `--executor standard` plans mutating steps and records `Authorized mutating step plan ready.`
- `--executor shell` runs the approved commands (`shlex`, no shell), records `exit` and
  `stdoutSha256` per command, and fails the step on the first unexpected exit.
- `--executor uribus` keeps its own runtime and refuses `--human-step`, `--receipt-out`,
  `--allow-shell-probes` explicitly instead of ignoring them.

## 5. Human boundaries

`step-final-safety-review` (the OQL epilogue) is a human confirmation, and
`boundary_code=owner_effect_confirmed` marks steps only the owner can assert. Acknowledgements are
applied before **and** after the machine waves, so a single `run … --human-done` completes a run whose
gates only become acknowledgeable once their dependencies settle.

## 6. Evidence

`--receipt-out PATH` writes `cotutorial.run-receipt/v1`: plan digest, run id, per-step outcome, probe
origin, and `commands: [{command, exit, stdoutSha256}]` — never raw stdout.

```
cotutorial receipt verify PATH      # recompute the digest, check schema and required fields
```

Verification proves the file is internally consistent. It says nothing about who produced it, which
is why every report ends with `integrity and structure only; this is never approval`.

## 7. Registry workflow

```
cotutorial registry save --id ops-x --title '…' --cmd "<command>" [--expect-exit N] --visibility private
cotutorial registry run  ops-x --executor shell --yes --cmd "<command>"
```

A saved step that declares a command is classed `write`, so it runs behind `--yes`. When a run ends
incomplete, the CLI prints the invocation that actually works, flags included.
