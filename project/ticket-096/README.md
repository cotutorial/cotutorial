# Ticket 096: launch-browser reports ready when the requested window never opened

- **ID**: ticket-096
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-11

## Goal and scope

`cotutorial twinerd launch-browser --execute` sets `status: ready` as soon as `GET /json/version`
answers. That proves an endpoint is alive, not that this call opened the page it asked for: an older
browser instance can hold both the CDP port and the profile and ignore the new launch. The session
that found this had `--url .../~my/access-tokens` reported ready with no such page open, and could
only prove the tunnel by opening the tab by hand.

- After CDP answers, the launcher reads `/json/list` and records `requested_url`, `requested_origin`,
  `url_open` and `cdp_diagnostics.open_targets`.
- `status` is `ready` only when a page on the requested origin is open (a redirect inside that origin
  counts), `cdp_ready_target_missing` when CDP answers but nothing on that origin is open, and
  `launched_cdp_pending` when CDP never answered.
- The diagnostics carry `next_action`: the exact `PUT /json/new?<url>` call for the missing case, or
  the noVNC hint when CDP is unreachable. `fallback_hint` no longer says "CDP ready" over an empty
  target list.
- `cotutorial twinerd launch-browser --execute` exits 3 with a one-line reason on stderr when the
  requested window did not open, and 0 otherwise.

Scope is `application`: `src/cotutorial/twinerd_bridge.py`, `src/cotutorial/cli.py`,
`tests/test_uribus_runtime.py` (its CDP fake asserted the defective contract) and
`tests/test_launch_browser_target_check.py`.

Observed but not changed here: `src/cotutorial/uribus_runtime.py` maps `planned` and
`launched_cdp_pending` to `passed`. The new status maps to `failed` there without an edit; the other
two deserve their own ticket.

The run was requested by the repository owner in the session of 2026-12-11 ("kontynuuj"), recorded
here as SESSION_EXECUTION_AUTHORIZATION. It covers implementation and local verification;
publication follows the protected delivery process.

## Acceptance criteria

- [x] AC-01: a CDP endpoint with no page on the requested origin yields `cdp_ready_target_missing`,
      not `ready`, and names the `PUT /json/new` remedy.
- [x] AC-02: a page on the requested origin counts, including a redirect within it, and `about:blank`
      accepts any open page.
- [x] AC-03: `launch-browser --execute` exits 3 when the window did not open and 0 when it did, with
      the reason on stderr.
- [x] AC-04: the full suite is green through the enrolled runtime and the governance check exits 0.

Evidence for AC-01 and AC-02: `tests/test_launch_browser_target_check.py` drives the launcher with a
CDP endpoint that answers `/json/version` and `/json/list` for chosen targets: another origin yields
`cdp_ready_target_missing` with `next_action` naming `PUT /json/new?<url>`; `https://svc.example/~login`
satisfies a request for `https://svc.example/~my/access-tokens` (a redirect inside the origin);
`http://` and `:8443` variants do not. Against the live CDP endpoint on this host the helper returned
0 page targets and `url_open=False`, which is exactly the state the old code called ready.
Evidence for AC-03: the same file asserts exit 3 with `no page on https://svc.example is open` on stderr,
and exit 0 once the requested page is open. Evidence for AC-04: full suite through the enrolled runtime,
190 passed; `./project/governance-check.sh --base origin/main --head HEAD` exit 0.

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
