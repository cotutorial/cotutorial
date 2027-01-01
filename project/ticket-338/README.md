# Ticket 338: Add curllm_core-free Playwright CDP attach fallback in curllm_bridge

- **ID**: ticket-338
- **Owner**: antigravity (SESSION_EXECUTION_AUTHORIZATION from human request 2026-12-31, PLF-44483)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

Add a fail-closed, `curllm_core`-free Playwright loopback CDP fallback in
`src/cotutorial/curllm_bridge.py` (`_PlaywrightCDPFallbackTab`,
`_open_playwright_cdp_fallback`, `find_system_chrome_executable`) so release
venvs missing `curllm_core` or cached `ms-playwright` binaries can still attach
safely to a Twinerd CDP endpoint without ever leaking credentials.

## Acceptance criteria

- [x] AC-01: Authorized by owner request on 2026-12-31 (`PLF-44483`, `kontynuuj`).
- [x] AC-02: Loopback CDP endpoint, origin scope, and display matching fail closed.
- [x] AC-03: Password/OTP fields remain blocked from generic `fill` actions.
- [x] AC-04: Focused pytest suite (`7 passed in 0.66s`) and `./project/governance-check.sh` (`GOV-PASS`) pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
