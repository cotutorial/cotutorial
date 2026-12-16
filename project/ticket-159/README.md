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

## Autonomous premium.pl access

A machine step with kind `write` and `"actions":[{"action":"premium_access"}]`
can verify a domain in an authorized account. Run a trusted tutorial with
`--executor twinerd --connector curllm --tab-url https://premium.pl --premium-access example.org --yes`.
Optionally attach a particular already open session with `--cdp-port` and
`--cdp-target-id`. The domain authorization is consumed by one action.
Neither a tutorial nor a manual step can grant this permission.

The action checks the domain list, then uses a unique Lockerless entry
for the exact HTTPS origin only if needed. The entry must have one
identifier field (username, login or email) and a password field. The
local lease client handles the two fields in memory. A rejected login,
challenge, ambiguous account, changed form or missing domain stops the
action without retries. Only an exact visible domain on the list proves
access. This operation does not edit DNS, copy sessions or acknowledge
a manual step. A private Firefox session closes when the command ends.

## Popup diagnostics

With the matching curllm build, the live preview counts dialogs, cookie
dialogs, sampled layers and child windows. For a single read-only hit test,
use `cotutorial twinerd preview --vm default --cdp-port 9333 --tab-url https://example.org --check-target '#save'`.
The selector should identify a unique element. Machine steps can use the
`detect_obstructions` action. A completed access check can still report
a covered DNS link. Covered login fields stop the premium.pl operation
before a lease request or form submission. No cookie preference is chosen.

## Optional diagnosis

For one target use `cotutorial twinerd preview --vm default --tab-url https://example.org --check-target '#save' --diagnose`.
An explicit `--cdp-port` attaches to the matching local browser. Without a
port the browser session uses Firefox. The new curllm build can add a
diagnostic hint for covered controls. Local rules are the default. The
node owner may set `CURLLM_UI_ROUTER=auto` for ambiguous observations
through the configured local oqllm gateway. No diagnosis runs on a timer.
The API accepts `premium_obstructions(session, domain, diagnose=True)`.
An observation is independent of permission to read a credential or submit.

## One-sentence premium.pl request

Route the premium.pl and Plesk command to an exact domain. Use the existing
Twinerd and Lockerless bridge, check signed authority, reconcile registrar
state and verify delegation before invoking Heyasa certificate operations.
Keep dry runs local. Do not infer consent from the text or a model score.

Use `cotutorial ask "Zmień w premium.pl DNS domeny przyklad.pl zgodnie ze strefą Pleska na panel.pl i wystaw TLS dla domeny i www" --plan --json` to preview a command without contacting a server. Remove the TLS clause for delegation only. A request starting with `Sprawdź` checks the delegation, TLS and website without accessing the vault or the browser. The CLI's `decide` command only plans this operation.

The local profile is `dns-cutover.json` in the Cotutorial configuration directory. It contains the Plesk `panel` hostname, its public IPv4 `address`, the Lockerless `entry` for the Plesk API key, Twinerd `vm`, optional Chromium `cdp_port` and absolute `adapter` path to the reviewed Heyasa install script `dns-cutover.py`. The bridge pins the script by SHA-256. Install dnspython, requests, curllm with Playwright, and a Firefox engine when not attaching to Chromium. Prepare an authoritative Plesk zone with ns1 and ns2 under the domain pointing at the same address, www aliased to the apex and no DS or IPv6. Review MX changes and the shared failure domain before approving.

An execution needs a signed TellMesh receipt with the exact planned URI, effect `exec`, principal `cotutorial-cli`, an independent approver and a future expiry. Pass it through the trusted launcher environment `COTUTORIAL_DNS_GRANT` or the protected file `dns-grants/DOMAIN.tmrcpt` in the configuration directory. Keep it out of prompts and logs. The verifier leases the HMAC key through Lockerless. No grant is issued by this command.

The adapter journals attempts under `runs/dns-cutover/DOMAIN` in this directory. Keep the directory across invocations. On an uncertain write, reconcile the panel before another submission. Rerunning the same sentence after an interruption reads the current state and resumes pending DNS validation when safe. The polling budget is twenty minutes. A pending result exits 1. A block or unresolved failure exits 2. A verified, preview or explicitly negated request exits 0. Check the JSON state for the result. A verified HTTPS result describes the local resolver and three sampled public resolvers at check time.
