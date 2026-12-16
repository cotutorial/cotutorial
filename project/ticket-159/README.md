# Ticket 159: Attach Twinerd to an existing browser tab via curllm CDP and scoped KVM

- **ID**: ticket-159
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-16

## Goal and scope

Add an opt-in connection to an already open Twinerd browser with curllm.
Preserve visible noVNC, human sign-in, scoped actions and run receipts.

## Acceptance criteria

- [x] Run the same browser actions in isolated Firefox without CDP.

- [x] Attach without launching Chrome, cloning the profile or transferring cookies.
- [x] Route CDP and page mouse/keyboard actions to the pinned tab in curllm.
- [x] Fail closed on ambiguous tabs, incompatible options and missing dependencies.

## Watch an existing browser

Install the curllm wheel with `curllm_core.cdp`, Playwright and
`twinerd-tui` in the same environment as cotutorial. The selected Twinerd
desktop must already have Chromium running with local CDP. Check the
display and viewer with `cotutorial twinerd status`. When the inventory
omits CDP, cotutorial uses `xdotool` to match the browser PID to a visible
window on that display.

```sh
cotutorial twinerd preview --vm default --cdp-port 9333 \
  --tab-url https://example.org --open-novnc
```

The terminal shows controls and their positions without field values or
page text. Use `--refresh 2` for two-second updates, `--once` for a single
frame and Ctrl+C to leave the browser open. Piped output emits one frame.
The optional local noVNC window displays the full desktop, including
information visible during login. Keep that window private.

## Run a tutorial

```sh
cotutorial run task.tutorial.json --executor twinerd --connector curllm \
  --vm default --cdp-port 9333 --tab-url https://example.org \
  --yes -g --gui-mode semantic
```

Use the same connector options with `registry run`. The graph updates at
step boundaries. The separate preview stays live across human steps.
The URL selects the exact origin and optionally an initial path. Add
`--cdp-target-id` to disambiguate tabs. Desktop action aliases operate
in viewport CSS pixels. Unsupported actions fail without retrying on the
desktop. Keep password and one-time code entry in human steps. A Lockerless
reference on a fill action must name the exact HTTPS origin and explicitly
select an account identifier (username, login or email).

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 48/100 |
| Complexity | M |
| Estimated effort | 50 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

## Firefox without CDP

Install the Firefox runtime with `python -m playwright install firefox`.
Use `cotutorial twinerd preview --tab-url https://example.org --open-novnc`
to watch and interact until Ctrl+C. For execution use
`cotutorial run task.tutorial.json --executor twinerd --connector curllm --tab-url https://example.org --yes`.
Each command without a port owns a new Firefox session on the selected
Twinerd display and closes it on exit, including a manual pause. A resumed
run cannot inherit its login. For an already open Chromium session keep
using an explicit port. No failure reroutes input to another browser.

For an interactive login, add `--wait-for-human login` when the manual
step ID is `login`. Complete it in the browser, then enter `done` in the
terminal. The same browser continues the saved run. An empty answer leaves
the run paused. This flag acknowledges only the named, sole pending human
step. It never satisfies missing grants or confirms other steps.
