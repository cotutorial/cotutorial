# Operations contract

Everything an operator (or a governance consumer) needs to run a cotutorial procedure without
guessing. Feature by feature this file answers one question: **what does a green step actually
prove?**

## 1. A step never reports success it did not observe

- A `read` step without a probe reports `unverified`, not `passed`. `unverified` is not a completed
  status, so the run stops claiming green and any dependent step stays blocked.
- A `read` step may check a page with `navigate`, `wait`, `wait_selector`, `assert_text`,
  `assert_url` and `screenshot`. They run with `--executor twinerd --yes`; a declared probe runs
  after them and decides. Otherwise the step says that the checks did not run, and without a probe
  it is `unverified`.
- Any other browser action in a `read` step (`click`, `fill`, `eval`, KVM input) fails the step
  before anything runs. Mark such a step `write`.
- Before the first DOM action of a step the executor brings the bound tab to the front. The result
  reports `tab_focus`; `failed` means that the page may have been hidden.
- A shipped template that cannot know what to observe carries
  `{"type": "needs_probe", "reason": "…"}`. It fails closed and names the way out.
- `PROBE shell` fails closed without `--allow-shell-probes`, and the command is `shlex`-split —
  never handed to a shell — so metacharacters stay literal.

### Trace a surface run and its resume

CoTutorial 0.12.0 accepts `--uribus-log` with `--executor surface` on both `run` and
`registry run`. Supply the same log path when resuming a saved run to append events under its
existing run ID.

```bash
cotutorial run tutorial.json --executor surface --env twinerd --surface gui \
  --env-target default --uribus-log trace.jsonl --receipt-out first-receipt.json --yes
cotutorial run --resume "$(jq -r .runId first-receipt.json)" --executor surface \
  --env twinerd --surface gui --env-target default --uribus-log trace.jsonl --yes
```

A successful Twinerd acknowledgement confirms that Twinerd started a process. It leaves the
process exit unverified. Put a separate read probe after the launch to check the expected outcome.
The saved run retains attempted launches, so resuming after a failed verification does not repeat
the launch. A log write failure is reported as a warning while the runner saves the run state.
The log contains step outcomes and run IDs and omits raw commands, tool replies, and probe output.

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
| `--human-step STEP_ID` | acknowledge exactly that human boundary; `STEP_ID` is the step `id` from the plan |
| `--human-done` | acknowledge every pending human boundary |

Matching is exact string equality: no prefixes, no wildcards. `run` prints a `note:` for every
`--cmd` entry that matched no step, and a skipped step lists its `bang_commands` plus the
`--cmd STEP_ID="<command>"` syntax that would run one.

`STEP_ID` is the exact step `id` the plan prints, for example `gate-a`,
`step-final-safety-review`, or an OQL block id such as `step-4-owner-approves-the-adoption`.
OQL block ids are built as `step-<N>-<block name>` where the block name is lowercased, every
run of characters outside `a-z0-9` becomes `-`, and the slug is cut to 48 characters; a name
that collides with an existing id gets an extra `-<N>` suffix. `--human-done` is bulk by
design: it marks every pending human boundary and lists the ids it closed on stderr, so pass
`--human-step STEP_ID` when only one boundary is meant.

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

The actor is `COTUTORIAL_RECEIPT_ACTOR` when that variable is set (`actor.source:
COTUTORIAL_RECEIPT_ACTOR`); otherwise a stored PersonAuth session (`cotutorial login`) supplies the
principal (`actor.source: personauth`). With a stored session the digest is signed with
`hmac-sha256` keyed by the session token (`signature: {alg, keyId, value}`). With neither,
`actor.identity` and `signature` are `null` and writing the receipt prints a warning. The digest
covers the unsigned body (with `signature` blanked), so existing unsigned receipts verify unchanged.

```
cotutorial receipt verify PATH      # recompute the digest, check schema and required fields
```

Verification proves the file is internally consistent, and validates an `hmac-sha256` signature
against the local PersonAuth session when one matches `keyId`. A well-formed signature with no
matching local session is reported as unverified, not rejected; unsupported signature formats are
errors. The report says nothing about approval, which is why every report ends with
`integrity and structure only; this is never approval`.

## 7. Registry workflow

```
cotutorial registry save --id ops-x --title '…' --cmd "<command>" [--expect-exit N] --visibility private
cotutorial registry run  ops-x --executor shell --yes --cmd "<command>"
```

A saved step that declares a command is classed `write`, so it runs behind `--yes`. When a run ends
incomplete, the CLI prints the invocation that actually works, flags included.

## 8. What a run report shows

The run report has an **Observed output** section. Under each step id it prints the stdout of every
read probe and of every executed step command. The run keeps 2000 characters of a probe's stdout and
the report shows 1200, and says how many it kept and how many it showed.

Redaction reaches known token prefixes, bearer tokens and PEM blocks only. The section header says
so; it is not a promise that the output is clean. A value the redactor does not recognise is shown
as it was, which is why a probe prints what it observed and never a secret.

## 9. Moving the secrets of an env file into Lockerless

```
export LOCKERLESS_HOST=https://service.example       # or pass --host
cotutorial twinerd env-to-lockerless .env            # plan: writes nothing
cotutorial twinerd env-to-lockerless .env --apply    # write exactly that plan
```

What a green plan proves:

- Each line is either an entry that would be written, under its name, or a line left in the file
  with the reason: a placeholder, whitespace, a reference to another variable, a path, a number, too
  short, a key that names configuration, a duplicate key, not `KEY=VALUE`, or an entry that already
  exists.
- The report carries key names and value lengths only. A value reaches `lockerless put` on
  standard input and is never a command argument.
- Nothing is planned without a host. The entry names and the origin that may later lease them
  depend on it, so a plan made without one would show other names than a later apply writes.
  Exit 2, and the vault is not asked.
- `--apply` classifies the file again and writes only what is still planned. An existing entry is
  never overwritten, every entry is stored as sensitive, and a refused entry fails the run with
  exit 1 without stopping the others. In `--json` mode stdout is the document and the one-line
  reason for a non-zero exit is on stderr.
- The env file is neither changed nor removed. After an import every value is in two places;
  removing the file and rotating what already leaked is an owner decision.

A connection string, a value followed by a comment and a multiline block are left alone on purpose:
the importer cannot be sure it holds the whole value. A password key is imported only with
`--username`.

Prove an entry with a lease, not with `lockerless get`:

```
lockerless exec --name <entry> --origin <host> --field password -- <consumer command>
```

## 10. Scenarios added since 0.10.0

| Scenario | What it is for |
| --- | --- |
| `env-secrets-to-lockerless` | section 9, behind one owner gate |
| `terminal-lease-settlement` | read what the lease controller would settle, acknowledge, apply exactly that plan, prove nothing remains |
| `ticket-scope-expansion` | widen a ticket's allowed paths so the fix its check needs can land |
| `policy-disabled-lease-cascade` | a disabled idle-takeover policy that turns every pull request red becomes one owner decision |
| `owner-decision-execution` | execute an owner decision through PersonAuth, TellMesh and Lockerless instead of a shell |

Three rules these scenarios follow:

- Every machine `read` step declares a probe (section 1). The scenarios that shipped without one
  (#78, #82, #87) broke `main` and were repaired by #80, #84 and #89.
- Every mutating step depends, directly or through another step, on a human step.
- `terminal-lease-settlement` and `env-secrets-to-lockerless` go further. Each has one mutating
  step, it declares exactly the plan command plus `--apply`, and the step after it plans again
  instead of trusting the exit code of the apply step. Both bind nothing machine-specific: no
  home directory and, for the import, no origin.

Smaller changes in the same release:

- The browser-clone template and the `seal-clipboard` and `share-service` plans use the origin
  hostname as the vault entry name, which is how `lockerless import --from browser` names an entry
  (#81, #83).
- A `lockerless_entry_exists` probe that meets a vault document of another shape reports the schema
  mismatch instead of a bare missing field (#86).
- `registry save` redacts each `bang_commands` element on its own, so the program name survives
  (#88).
- `docs/plan/` holds the remaining-work plan and the queued ticket payloads for every blocked
  delivery (#85).
