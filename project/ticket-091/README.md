# Ticket 091: show observed probe output and add the terminal lease settlement scenario

- **ID**: ticket-091
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-11

## Goal and scope

An operational cotutorial is only transparent if the operator can read what each step observed.
Today the run report prints a byte count for a shell probe ("exited 0 (859 B stdout)") and leaves the
stdout in the saved run state, where nobody looks before approving the next step.

- `format_run_report` prints an **Observed output** section: the stdout of every read probe and of
  every executed step command, under the step id, bounded, with known token patterns redacted.
  Redaction reaches known token prefixes, bearer tokens and PEM blocks only; the header says so.
- A new runnable scenario, `terminal-lease-settlement`, relies on it: the repository's own lease
  controller reports what it would settle, the owner reads that plan and acknowledges, and only then
  is exactly that plan applied and re-verified.

Scope is `application`: `src/cotutorial/runner.py`, `src/cotutorial/data/uribus-scenarios.json` and two
test files. `CHANGELOG.md` (governance) and `docs/OPERATIONS.md` (integration) cannot be edited here;
both need an entry for this behaviour change at the next release.

The run was requested by the repository owner in the session of 2026-12-11 ("create a cotutorial for
operational tasks, transparent for me, and run it"), recorded here as SESSION_EXECUTION_AUTHORIZATION.
It covers implementation and local verification; publication follows the protected delivery process.

## Acceptance criteria

- [x] AC-01: The report shows a read probe's stdout and an executed step command's stdout under the
      step id, and adds no section when nothing was observed (`tests/test_run_report_observed_output.py`).
- [x] AC-02: A known token pattern is redacted, the excerpt is bounded, and the report states how many
      characters were kept and shown (same file).
- [x] AC-03: `terminal-lease-settlement` is discoverable and valid; its only mutating step depends on
      the owner gate and declares exactly the plan command plus `--apply`
      (`tests/test_terminal_lease_settlement.py`).

Evidence for AC-01 to AC-03: full suite through the enrolled runtime, `wellman run --root <checkout> --
python -m pytest -q`, 169 passed, `GOV-PASS` from the governance plugin. Tests import from `src/`, so the
checkout needs the Rust kernel built in tree (`cargo build --release --locked` in
`crates/cotutorial-kernel`); a wheel install alone does not satisfy them.
- [x] AC-04: `./project/governance-check.sh --base origin/main --head HEAD` passes: exit 0,
      `GOV-PASS: passed (0 errors, 0 warnings)`. Re-run for the amended commit that carries this line.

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
