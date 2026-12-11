# Changelog

## 0.11.0 — 2026-12-11

Cotutorials that show what they observed, move a secret out of an env file, and verify themselves.
Details: [docs/OPERATIONS.md](docs/OPERATIONS.md).

- **The run report shows what each step observed.** An **Observed output** section prints the stdout
  of every read probe and of every executed step command under the step id, bounded to 1200 of the
  2000 characters the run keeps. Redaction reaches known token prefixes, bearer tokens and PEM
  blocks only, and the header says so.
- **`cotutorial twinerd env-to-lockerless <file>`.** Plans which lines of an env file become
  Lockerless entries and why every other line is left alone. Planning is the default; `--apply`
  writes exactly that plan. A value reaches `lockerless put` on standard input and is never a
  command argument. An existing entry is never overwritten, and nothing is planned without a host
  (`--host` or `LOCKERLESS_HOST`). The env file is neither changed nor removed.
- **Five runnable scenarios.** `env-secrets-to-lockerless`, `terminal-lease-settlement`,
  `ticket-scope-expansion`, `policy-disabled-lease-cascade` and `owner-decision-execution`. Every
  read step among them declares a probe, and every mutating step depends on a human step.
- **One name per vault entry.** The browser-clone template and the `seal-clipboard` and
  `share-service` plans use the origin hostname, which is how `lockerless import --from browser`
  names an entry.
- **Failures say what is wrong.** A `lockerless_entry_exists` probe reports a schema mismatch
  instead of a bare missing field, and `registry save` redacts each `bang_commands` element on its
  own so the program name survives.
## 0.10.0 — 2026-12-10

Behaviour changes that make a green step mean something, plus the evidence chain around a run.
Details: [docs/OPERATIONS.md](docs/OPERATIONS.md).

- **A read step no longer reports success it did not observe.** `execute_read_probe(None)` returned
  `passed` with "No automated probe configured"; it now returns `unverified`, which is not a completed
  status, so the run stops claiming green and dependents stay blocked.
- **OQL steps declare their own verification.** `PROBE <kind>` and repeated `EXPECT <key> <value>`;
  new kinds `shell`, `file_contains`, `git_ref`, and the fail-closed placeholder `needs_probe` for
  shipped steps whose parameters only the operator knows.
- **`--executor shell`.** Approved commands run with `shlex` (never a shell) and record `exit` and
  `stdoutSha256`; the first unexpected exit fails the step. `--cmd` approves by exact match or binds
  one step, `--expect-exit` declares a non-zero success code, unused `--cmd` entries are reported.
- **`--probe STEP_ID=<json>`.** The operator supplies the missing probe; the result records
  `probe_source: override`, and a `shell` override still needs `--allow-shell-probes`.
- **Run receipts and their verifier.** `--receipt-out` writes `cotutorial.run-receipt/v1` (plan digest,
  per-step outcome, probe origin, command exit and stdout digest — never raw stdout) and
  `cotutorial receipt verify` re-derives the digest and schema without trusting the emitter.
- **Human boundaries behave.** The OQL epilogue is a human confirmation, `--human-step` acknowledges
  exactly one gate, and acknowledgements apply after the machine waves so one invocation can finish.
- **Failures explain themselves.** A failed `shell` probe appends the redacted stderr tail
  (`EXPECT exit 0, got 1 | stderr: …`) and records `stderrSha256`.
- Registry: saved steps keep ids and command text, unknown ids fail closed, and an incomplete run
  prints the invocation that actually works.

## Unreleased — 2026-12-09

- `cotutorial twinerd workspace --form-only` serves a standalone human input link (no VNC/chat)
  for OTP/email codes, passwords or API keys. The value is piped to Lockerless over stdin; automation
  leases it by name/origin/field.
- Closed the lifecycle metadata for merged packaging tickets 032/034/036 and the form-only ticket 038,
  so their historical scopes no longer block new governance work.

## 0.1.0

- Initial development seed.
