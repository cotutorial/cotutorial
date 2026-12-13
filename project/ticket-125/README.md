# Ticket 125: Fix twinerd-action registry round-trip shell quoting and machine step actor

- **ID**: ticket-125
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Make `twinerd-action` registry serialization shell-safe (`shlex.quote`) so `api.cotutorial.com` (`shlex.split`/`shlex.join`) preserves JSON quotes losslessly, keep display redaction resilient on malformed payloads, and mark `--action` steps in `cotutorial registry save` as `actor: "machine"`, `kind: "write"` (omitting `bang_links` that previously forced step-1 into `actor: "human"`).

## Acceptance criteria

- [x] AC-01: `encode_twinerd_action_command` / `decode_twinerd_action_command` survive `shlex.join(shlex.split(...))` and support `twinerd-action-b64`.
- [x] AC-02: `redact_twinerd_action_command` handles malformed `twinerd-action` strings safely.
- [x] AC-03: `cotutorial registry save --action --tab-url` marks all action steps `actor="machine"`, `kind="write"` cleanly.

## Evidence

- `PYTHONPATH=src pytest tests/test_twinerd_tab_executor.py tests/test_browser_tab_picker.py tests/test_tab_share.py tests/test_registry_step_command.py -q` -> `27 passed in 0.56s`.
- `PYTHONPATH=src pytest -q` -> `263 passed in 42.71s`.
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.
- Live `api.cotutorial.com` E2E: `registry save --id digitname-tab-verify-20261213 ...` + `registry run ... --executor twinerd --tab-url https://digitname.com/public --dry-run` -> all 4 steps returned `[AUTO]` (`actor=machine`) with lossless single-quoted `twinerd-action` JSON payloads and clean fail-closed `--yes` hint.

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
