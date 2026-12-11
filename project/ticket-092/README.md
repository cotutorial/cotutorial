# Ticket 092: import env file secrets into lockerless behind an owner gate

- **ID**: ticket-092
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-11

## Goal and scope

A secret that lives in an env file is readable by everything that can read the checkout, and it gets
copied into shells, logs and conversations. It should live in Lockerless, where a consumer receives a
short lease instead of a file.

- `cotutorial twinerd env-to-lockerless <file>` plans the import: for each line it names the entry it
  would create or the reason the line is left alone. Planning is the default; nothing is written
  without `--apply`.
- A value reaches `lockerless put` on standard input. It is never a command argument, never logged
  and never returned; the report carries key names and value lengths only.
- The importer refuses to plan without a host (`--host`, or `LOCKERLESS_HOST` in the environment),
  because the entry names and the origin that may later lease them both depend on it. It never
  overwrites an existing entry, never changes or removes the env file, and stores each entry as
  sensitive.
- A new runnable scenario, `env-secrets-to-lockerless`, has the shape plan, owner gate, apply, plan
  again. Step 4 requires the report to say that nothing is left to import and does not take the exit
  code of step 3 as proof.

Scope is `application`: one new module, `src/cotutorial/cli.py`, `src/cotutorial/data/uribus-scenarios.json`
and two test files. `CHANGELOG.md` (governance) and `docs/OPERATIONS.md` (integration) cannot be
edited here; both need an entry for this behaviour change at the next release.

The run was requested by the repository owner in the session of 2026-12-11 ("tak, uzywaj tez
lockerless, zamiast .env", then agreement to contributing the importer and the scenario through a
ticketed pull request), recorded here as SESSION_EXECUTION_AUTHORIZATION. It covers implementation
and local verification; publication follows the protected delivery process.

## Acceptance criteria

- [x] AC-01: The default is a plan and writes nothing; every line that is not imported names its
      reason; the report carries no value (`tests/test_env_to_lockerless.py`).
- [x] AC-02: `--apply` sends each value on standard input and never as an argument; an existing entry
      is never overwritten; a refused entry fails the run without echoing the value (same file).
- [x] AC-03: Without a host nothing is planned and the vault is not asked; the environment can
      supply the host (same file).
- [x] AC-04: `env-secrets-to-lockerless` is discoverable and valid; its only mutating step depends on
      the owner gate and declares exactly the plan command plus `--apply`; it binds no origin
      (`tests/test_env_to_lockerless_scenario.py`).
- [x] AC-05: `./project/governance-check.sh --base origin/main --head HEAD` exits 0.

Evidence for AC-01 to AC-04: full suite through the enrolled runtime, `wellman run --root <checkout> --
python -m pytest -q`, 184 passed, `GOV-PASS` from the governance plugin. Tests import from `src/`, so the
checkout needs the Rust kernel built in tree (`cargo build --release --locked` in
`crates/cotutorial-kernel`); a wheel install alone does not satisfy them.

Also observed against the local `lockerless` command, with placeholder values only: a plan reported two
entries to import and three lines skipped with their reason; `--apply` stored both as sensitive entries
bound to the host; planning again reported `would_import: 0`; a second `--apply` wrote nothing because
both entries already existed. The two probe entries were deleted afterwards.

## Tracking boundaryains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 60 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
