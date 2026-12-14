# Ticket 153: Auto-open URL in launch-browser CDP and avoid loopback novnc_url in share-tab (PLF-010)

- **ID**: ticket-153
- **Owner**: antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-14

## Goal and scope

Fixes cotutorial/cotutorial#161 (PLF-010):
1. When Chrome is already listening on the target CDP port during `cotutorial twinerd launch-browser --execute`, automatically open the requested URL via `/json/new?<url>` and re-verify open targets before failing with `cdp_ready_target_missing`.
2. Prevent `share-tab` from leaking loopback `127.0.0.1` `novnc_url` into `twinerd_ref` for remote `url.twinerd.com` recipients; prefer routable HTTPS `novnc_relay_url`.
3. Read the unified `targets.json` (`twinerd.targets-registry/v1`) across `discover_twinerd_targets()` and `resolve_live_twinerd_display()` so `status`, `launch-browser`, and `share-tab` report consistent displays/ports for `default`.

## Acceptance criteria

- [x] AC-01: `launch_vm_browser_with_cdp` opens a new tab via `/json/new` on an already-listening CDP Chrome and verifies it.
- [x] AC-02: `share_browser_tab_session` selects `novnc_relay_url` / non-loopback HTTPS URL and never places `127.0.0.1` into `twinerd_ref.novnc_url`.
- [x] AC-03: `discover_twinerd_targets` and `resolve_live_twinerd_display` honor unified `targets.json`.
- [x] AC-04: Pass pytest and `./project/governance-check.sh --base origin/main`.

## Execution authorization

- `SESSION_EXECUTION_AUTHORIZATION` granted by owner prompt (`wszytsko po koleji`) for `cotutorial/cotutorial#161`.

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
| Estimated effort | 60 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
