# Ticket 339: Retry probe_tls briefly after Plesk sslit reports secured

- **ID**: ticket-339
- **Owner**: antigravity (SESSION_EXECUTION_AUTHORIZATION from human request 2026-12-31, `kontynuuj`)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

Fix the live race observed on `radar.fabless.pl`: Plesk `sslit --certificate -issue`
returned `code: 0` (`The domain radar.fabless.pl was secured.`) while nginx took
a few seconds to reload, causing an immediate `probe_tls()` in `issue_letsencrypt()`
to report the previous self-signed certificate.

## Acceptance criteria

- [x] AC-01: Authorized by owner request on 2026-12-31.
- [x] AC-02: `_probe_tls_after_issue()` retries briefly on `OSError` or non-matching `covers_host` until nginx reloads.
- [x] AC-03: Unit test (`10 passed in 0.29s`) and `./project/governance-check.sh` (`GOV-PASS`) pass.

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
