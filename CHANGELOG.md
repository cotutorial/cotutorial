# Changelog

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
