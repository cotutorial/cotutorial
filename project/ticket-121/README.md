# Ticket 121: Transfer domain-scoped Firefox session cookies and sessionStorage via CDP into Twinerd browser

- **ID**: ticket-121
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13
- **Authorization**: `SESSION_EXECUTION_AUTHORIZATION` (explicitly requested by the user on 2026-12-13)

## Goal and scope

Transfer the live domain-family-scoped session (persistent `cookies.sqlite` + in-memory `recovery.jsonlz4` session cookies + per-tab `sessionStorage`) from host Firefox directly in-memory over loopback Chrome DevTools Protocol (`Network.setCookies` + origin-scoped `Page.addScriptToEvaluateOnNewDocument`) when opening a selected tab inside Twinerd (`src/cotutorial/browser_picker.py`, `src/cotutorial/workspace_server.py`):

1. Never expose cookie or `sessionStorage` values in stdout, logs, JSON responses, or errors; return only non-secret counts, hosts, origins, and `fallback_panel_url`.
2. Strictly filter cookies and `sessionStorage` by `_host_matches_domain_family(cookie_host, target_host, extra_hosts)`.
3. Wire `transfer_session` option into `workspace_server.py` (`POST /local/open-tab` + UI checkbox) and add `--no-transfer-session` to `browser_picker.py`.
4. Add unit tests in `tests/test_browser_tab_picker.py`.

## Acceptance criteria

- [ ] AC-01: `_host_matches_domain_family` matches same-family subdomains/TLDs (e.g. `front-cloudpanel.ionos.com` -> `.ionos.de`, `cloudpanel.ionos.de`, `dcd.ionos.com`) and rejects unrelated hosts.
- [ ] AC-02: `_extract_firefox_session_bundle` merges `cookies.sqlite`, `recovery.jsonlz4` session cookies, and tab `sessionStorage` in-memory without writing secrets to disk or returning secret values.
- [ ] AC-03: `open_selected_tab_in_twinerd(..., transfer_session=True, execute=True)` injects cookies and origin-scoped `sessionStorage` via loopback CDP before navigating, and never leaks secrets in returned JSON.
- [ ] AC-04: `workspace_server` forwards `transfer_session` and targeted pytest + `./project/governance-check.sh` pass (`GOV-PASS`).
