# Ticket 119: Add multi-browser and top-10 recent tabs picker for Twinerd workspace and CLI

- **ID**: ticket-119
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13
- **Authorization**: `SESSION_EXECUTION_AUTHORIZATION` (explicitly requested by the user on 2026-12-13)

## Goal and scope

Add multi-browser detection and top-10 most-recently-accessed tab selection across native and Snap/Flatpak Firefox plus Chromium-family browsers (`chrome`, `chromium`, `brave`) for Twinerd workspace and interactive CLI (`python3 -m cotutorial.browser_picker`):

1. Optimize `_decompress_mozlz4` and fix `detect_host_browsers` in `src/cotutorial/secret_relay.py` so Snap Firefox (`snap/firefox/common/.mozilla/firefox`) is ranked over stale/empty `.mozilla/firefox` profiles, and add `list_recent_browser_tabs` with sanitized URLs, redacted titles, `last_accessed_ms` sorting, and in-memory SQLite `History` enrichment/fallback.
2. Add `src/cotutorial/browser_picker.py` providing interactive browser + top-10 tab selection and fail-closed HTTP(S) launch into Twinerd (`launch_vm_browser_with_cdp` + optional domain clone plan + TellMesh connect link).
3. Wire `GET /local/browser-tabs`, `POST /local/open-tab`, and browser/tab dropdown controls into `src/cotutorial/workspace_server.py`.
4. Add unit tests in `tests/test_browser_tab_picker.py` and keep `tests/test_secret_relay.py` and `tests/test_workspace_form.py` green.

## Acceptance criteria

- [ ] AC-01: `detect_host_browsers` and `list_recent_browser_tabs` rank active Snap Firefox over empty native profiles, sanitize secrets from URLs/titles, sort by recency (`last_accessed_ms` DESC), and cap at `limit` (default 10).
- [ ] AC-02: `cotutorial.browser_picker` supports interactive and non-interactive (`--browser`, `--tab`, `--url`, `--list-only`, `--execute`, `--json`) selection and fails closed on invalid URLs/indices.
- [ ] AC-03: `workspace_server` serves `GET /local/browser-tabs`, CSRF-protected `POST /local/open-tab`, and browser/tab dropdown UI elements.
- [ ] AC-04: Targeted pytest suites and `./project/governance-check.sh` pass inside the ticket worktree.
