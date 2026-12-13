# Ticket 124: Add scoped-tab noVNC Twinerd CDP and KVM scenario executor

- **ID**: ticket-124
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Add `--executor twinerd` and `POST /local/run-tab-scenario` to Co-Tutorial so tutorials, user registry templates (`https://user.cotutorial.com/?template=...`), and the local Twinerd Workspace can execute multi-step Chrome CDP + noVNC/KVM desktop automation autonomously inside one strictly domain-scoped browser tab (`--tab-url` / `--tab N`) with host-browser session transfer and zero secret exposure.

## Scope

- `src/cotutorial/twinerd_executor.py`: `TabScopeConfig`, `BoundTabSession`, `TabScopeViolationError`, domain-family URL gate (`assert_url_in_tab_scope`), action encoding/decoding (`twinerd-action <json>`), `bind_scoped_tab_session`, `execute_cdp_tab_action`, `execute_kvm_tab_action` (focused tab URL re-check + paired `control_acquire`/`control_release`), and `execute_twinerd_step`.
- `src/cotutorial/models.py`: mark registry steps with structured `actions` as `kind="write"`.
- `src/cotutorial/runner.py`: extend `run_tutorial` with `--executor twinerd` support and scoped tab session parameters (`tab_url`, `tab_index`, `browser`, `novnc_url`, `transfer_session`, `vm`, `connector`, `cdp_port`) while keeping `--yes` fail-closed.
- `src/cotutorial/cli.py`: expose `--executor twinerd` + tab-binding flags on `run` and `registry run`, plus `--action` / `--tutorial-file` / `--tab-url` on `registry save`.
- `src/cotutorial/workspace_server.py`: add scoped-tab CDP/KVM scenario UI controls (`#tab-scenario-actions`, `#tab-scenario-target`, `runTabScenario()`) and `POST /local/run-tab-scenario`.
- `tests/test_twinerd_tab_executor.py`: unit and integration coverage for scope enforcement, CDP/KVM execution, `control_acquire`/`control_release` pairing, secret redaction, fail-closed `--yes`, CLI commands, and workspace HTTP endpoint.

## Acceptance criteria

- [x] AC-01: `--executor twinerd` binds execution to one domain family (`--tab-url` / `--tab`) and blocks cross-domain CDP navigation or drifted-tab KVM input with `TabScopeViolationError`.
- [x] AC-02: Host browser session cookies/storage transfer is scoped to the selected domain and secrets (`fill.value`, `kvm_type.text`, cookies, tokens) never leak into stdout, step results, or receipts.
- [x] AC-03: `cotutorial run`, `cotutorial registry run`, `cotutorial registry save --action`, and Twinerd Workspace `POST /local/run-tab-scenario` round-trip CDP + KVM scenarios cleanly.
- [x] AC-04: Machine write steps remain fail-closed without `--yes`.

## Evidence

- `PYTHONPATH=src pytest tests/test_twinerd_tab_executor.py tests/test_browser_tab_picker.py tests/test_tab_share.py tests/test_registry_step_command.py tests/test_portal_sync_and_runs.py tests/test_expect_exit_and_hint.py -q` -> `34 passed in 1.49s`.
- `PYTHONPATH=src pytest -q` -> `262 passed in 45.03s`.
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.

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
