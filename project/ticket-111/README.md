# Ticket 111: Unify TellMesh grant verification, --var rendering, ecosystem URI dispatch, and UriBus executor receipts

- **ID**: ticket-111
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13

## Goal and scope

Unify TellMesh grant verification (`tmrcpt1.` Format A + Format B, ISO-8601 expiry, `exec`/`execute` aliasing, HMAC verification), `--var KEY=VALUE` template rendering, native ecosystem `proc://` URI dispatch (`personauth`, `lockerless`, `tellmesh`, `heyasa`, TellMesh-verified `governance/owner-handoff/apply`), and unified `--executor uribus` support (`--allow-shell-probes`, `--human-step`, `--receipt-out`, `--cmd`).

## Acceptance criteria

- [x] AC-01: `pytest` tests covering Format A/B receipts, `--var`, ecosystem URIs, protected `owner_handoff` refusal/acceptance, and `--executor uribus` receipts pass, and `./project/governance-check.sh --format text` reports `GOV-PASS`.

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
