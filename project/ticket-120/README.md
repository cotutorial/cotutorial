# Ticket 120: Bind browser picker and workspace open-tab to live noVNC X11 display with --ozone-platform=x11

- **ID**: ticket-120
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13
- **Authorization**: `SESSION_EXECUTION_AUTHORIZATION` (explicitly requested by the user on 2026-12-13)

## Goal and scope

Fix black noVNC screens when opening a selected browser tab in Twinerd (`browser_picker.py` and `workspace_server.py`):

1. Discover running `Xtigervnc`/`Xvnc` + `twinerd-bridge`/`websockify` processes directly in `src/cotutorial/browser_picker.py` (`discover_live_novnc_displays`, `resolve_live_twinerd_display`) instead of spawning new throwaway `twinerd-mcp` displays on every launch, matching `--novnc-url` port or `--display` to the exact active noVNC stream.
2. Launch Chrome strictly on the resolved X11 display (`_build_x11_chrome_env` setting `DISPLAY` and `XDG_SESSION_TYPE=x11` while stripping `WAYLAND_DISPLAY`, `WAYLAND_SOCKET`, `XAUTHORITY`, plus `--ozone-platform=x11`, `--window-position=0,0`, `--window-size=<W>,<H>`, display-scoped `--user-data-dir`, and free CDP port fallback).
3. Forward `novnc_url` in `src/cotutorial/workspace_server.py` (`POST /local/open-tab`) and sync `#novnc` / `#frame.src` in the UI (plus add a `Połącz noVNC` button).
4. Update and expand unit tests in `tests/test_browser_tab_picker.py`.

## Acceptance criteria

- [ ] AC-01: `discover_live_novnc_displays` and `resolve_live_twinerd_display` bind Chrome to the matching running noVNC X11 display (e.g., port `32869` -> `:100`) without spawning extra displays.
- [ ] AC-02: Chrome launch env removes `WAYLAND_DISPLAY`/`WAYLAND_SOCKET`/`XAUTHORITY` and passes `--ozone-platform=x11` with target geometry.
- [ ] AC-03: `workspace_server` forwards `novnc_url` through `POST /local/open-tab` and keeps iframe synced.
- [ ] AC-04: Targeted pytest suites and `./project/governance-check.sh` pass inside the ticket worktree.
