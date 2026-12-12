# Ticket 093: fail a test session once with the fix when the native kernel is missing

- **ID**: ticket-093
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-11

## Goal and scope

Running the tests in a fresh cotutorial checkout needs two things that were written nowhere: a `.venv`
with pytest (the enrolled runtime refuses a checkout without one) and the Rust kernel built in tree,
because tests import `cotutorial` from `src/`. Without the kernel every test failed with its own
`NativeArtifactError` traceback, and none of them said what to do (ticket-091: 19 failed, 5 passed).

- `tests/conftest.py`: at session start, once, after the governance plugin's own start, a checkout
  whose kernel is not usable ends the session with the cause and the fix. `--collect-only` needs no
  kernel. The message is printed once: pytest echoes an exit message on stderr a second time, so the
  exit itself carries no text.
- The missing-kernel `NativeArtifactError` now names `cargo build --release --locked` in
  `crates/cotutorial-kernel` and says that tests import from `src/`.

Scope is `application`, four files, declared to the allocator with `--path`. ticket-092 was active in
the same workstream; its paths are disjoint from these.

The owner asked in the session of 2026-12-11 to continue with this follow-up, recorded here as
SESSION_EXECUTION_AUTHORIZATION: implementation and local verification. Publication follows the
protected delivery process.

## Acceptance criteria

- [x] AC-01: A session without the kernel ends once, with the cause and the fix, and reports nothing
      as run (`tests/test_kernel_guard.py`).
- [x] AC-02: A session with the kernel runs normally, and `--collect-only` needs no kernel (same file).
- [x] AC-03: The missing-kernel message names the in-tree build and the `src/` import
      (`tests/test_native_artifact_message.py`).
- [x] AC-04 (guard/governance): `./project/governance-check.sh --base origin/main --head HEAD` passes.
- [ ] AC-05 (full suite): 214 passed, 2 pre-existing failures in `test_uribus_runtime`/`test_urirun_gate` because pinned `uritlog 0.4.0` rejects `kind=template`; the kernel guard itself is green. This needs the separate urirun_gate/urtlog contract follow-up.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 56/100 |
| Complexity | M |
| Estimated effort | 57 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
