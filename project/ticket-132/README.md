# Ticket 132: Fix TellMesh tab-share PersonAuth SSO, add --share-twinerd and flicker-free live GUI links

- **ID**: ticket-132
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Fix TellMesh tab-session PersonAuth SSO fallback, add `--share-twinerd` to `cotutorial run` and `cotutorial registry run`, surface live `https://share.twinerd.com/s/<id>`, `https://url.twinerd.com/s/<id>`, and local noVNC links, and eliminate live TTY redraw flicker in `-g`/`--graph`.

- `src/cotutorial/tab_share.py`: prefer PersonAuth `pa_at_*` tokens over Heyasa `hsc_*` device tokens, retry alternate credentials on HTTP `401`, emit `share_twinerd` alongside `url_twinerd`, and provide `share_twinerd_session()`.
- `src/cotutorial/runner.py` & `src/cotutorial/cli.py`: add `--share-twinerd`, `--share-scope`, `--share-users`, `--share-access` on `run` and `registry run`, emit `twinerd_session_bound`, and always show clickable noVNC / share links.
- `src/cotutorial/graph_view.py`: keep `Share:` / `noVNC:` row visible even over PNG screenshots, show live elapsed timer `t=...s`, and use in-place `\x1b[H`/`\x1b[K`/`\x1b[J` + `\x1b[?25l`/`\x1b[?25h` instead of `\x1b[2J` clear-screen flicker.
- `tests/test_tab_share.py` & `tests/test_graph_view.py`: unit coverage for auth fallback, `--share-twinerd`, link row preservation, elapsed timer, and flicker-free TTY redraw.

## Acceptance criteria

- [x] AC-01: PersonAuth `pa_at_*` SSO works even when a Heyasa `hsc_*` token is present, with HTTP 401 candidate retry.
- [x] AC-02: `--share-twinerd` creates and surfaces `share.twinerd.com/s/<id>`, `url.twinerd.com/s/<id>`, and local noVNC links across CLI and `-g`.
- [x] AC-03: `-g` live repaint avoids `\x1b[2J` flicker, shows elapsed time `t=`, and keeps the `Share:` / `noVNC:` line visible alongside PNG frames.
- [x] AC-04: `tests/test_tab_share.py`, `tests/test_graph_view.py`, full `pytest`, and `./project/governance-check.sh` pass.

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
