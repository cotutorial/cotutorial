# Ticket 331: Bind declared probe artifact digests into run receipts

- **ID**: ticket-331
- **Owner**: agent:claude
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-30

## Goal and scope

Ticket-330 binds a probe's stdout into the run receipt. A probe that writes its result to a file, such as the
`report.json` of the Atlas bottleneck collector, is still unbound, so that file can be replaced under an
unchanged receipt (Scope Ecosystem Atlas r6.84, HST-11).

A shell probe may declare `artifacts: [relative path, ...]`. After the command the runner hashes each file,
fails the probe when one cannot be bound, and the receipt carries `{path, bytes, sha256}`.
`verify_run_receipt(step_artifacts=...)` compares files with those digests.

`SESSION_EXECUTION_AUTHORIZATION`: the user asked to continue the open HST-11 work in the session of 2026-12-30.

Limits: a digest shows what the file held after the probe, not that this run wrote it. Refusing to overwrite an
earlier report belongs to the tool that writes it. The CLI option waits for ticket-322 (`cli.py`).

## Acceptance criteria

- [x] AC-01: Declared artifacts are bound with path, size and SHA-256; probes without `artifacts` behave as before.
- [x] AC-02: A missing, absolute, `..`, symlinked, duplicate or malformed artifact declaration fails the probe.
- [x] AC-03: A same-size artifact swap under an unchanged receipt is rejected; unbound names fail closed.
- [x] AC-04: New tests fail on the previous code; the full suite and `./project/governance-check.sh` pass.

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
