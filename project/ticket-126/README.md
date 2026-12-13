# Ticket 126: Add twinerd tabs CLI, tab-match binding, domain-bound Lockerless fill/kvm_type, rich CDP actions and blocker diagnostics

- **ID**: ticket-126
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Extend Co-Tutorial's scoped-tab noVNC/Twinerd executor with practical day-to-day UX and security features:
- `cotutorial twinerd tabs [--browser ...] [--match ...] [--json]` to list recent host browser tabs with 1-based `--tab N` indices and sanitized domains/titles.
- `--tab-match SUBSTRING` on `cotutorial run`, `cotutorial registry run`, and `POST /local/run-tab-scenario` to attach directly to whichever open tab matches a domain/title without manually checking indices.
- Domain-bound Lockerless input (`"lockerless": {"name", "origin", "field"}`) for CDP `fill` and KVM `kvm_type`, enforcing `assert_url_in_tab_scope(origin, bound_host)` BEFORE leasing so secrets can never be injected cross-domain or leaked in outputs.
- Rich CDP actions (`select`, `check`, `assert_url`, case-insensitive `assert_text`) plus redacted DOM title/excerpt diagnostics on assertion failure, fallback handling when `analyze_blocker` receives empty `root_cause`, and fixing `--cdp-port` auto-resolution in `cotutorial run`.

## Acceptance criteria

- [x] AC-01: `cotutorial twinerd tabs` and `--tab-match` resolve host tabs cleanly without leaking query strings or external domains.
- [x] AC-02: Domain-bound Lockerless `fill` / `kvm_type` refuses cross-domain origins before leasing and never exposes leased values.
- [x] AC-03: `select`, `check`, `assert_url`, case-insensitive `assert_text`, redacted failure excerpts, and deterministic `analyze_blocker` fallback pass unit & live E2E tests.

## Evidence

- `PYTHONPATH=src pytest tests/test_twinerd_tab_executor.py tests/test_browser_tab_picker.py tests/test_tab_share.py tests/test_registry_step_command.py -q` -> `30 passed in 0.37s`.
- `PYTHONPATH=src pytest -q` -> `266 passed in 46.71s`.
- `./project/governance-check.sh` -> `GOV-PASS: passed (0 errors, 0 warnings)`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 60/100 |
| Complexity | L |
| Estimated effort | 63 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
