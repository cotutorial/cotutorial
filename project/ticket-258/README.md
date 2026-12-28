# Ticket 258: Scan Google payments in a scoped Twinerd browser

- **ID**: ticket-258
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-28

## Goal and scope

Add read-only Google transaction collection on a verified Twinerd display. Use a dedicated browser, private exports, repeatable scans and explicit incomplete results at interactive sign-in, unknown views or pagination limits.

## Acceptance criteria

- [x] AC-01: Parse Polish and English transaction evidence and distinguish repeated purchases from duplicated records.
- [x] AC-02: Never fall back to the host desktop. Missing identity, login and unverified completion cannot pass as a complete scan.
- [x] AC-03: Exercise the CLI and Twinerd boundaries with synthetic data.

## Running the scan

Use Linux with a running, attached Twinerd target, Chrome or Chromium and the
Playwright Python package (available with the existing dns extra). Reserve
a dedicated target for one account. Run `cotutorial google-scan --vm default --login`,
sign in on that desktop, then close its Chrome window. The sign-in command
returns 2 while awaiting this human step.

Run `cotutorial google-scan --vm default --year 2026 --enroll` once. The scanner
binds the single visible Google identity to the local profile. Alternatively
provide the expected address via COTUTORIAL_GOOGLE_ACCOUNT. Subsequent runs
use `cotutorial google-scan --vm default --year 2026`. Repeat from an existing
scheduler if desired. Expired sign-in requires another interactive login.
The scanner never enters passwords, confirms challenges or makes payments.

By default the scanner reads Payments activity, current subscriptions and
payment methods, Wallet transactions and the Gmail receipt search. Use
`--source payments|subscriptions|methods|wallet|gmail` to select one.
The year filters transactions and mail. Catalog entries are current snapshots.
A visible date alone does not establish a contract term. Gmail reads subjects,
dates and snippets of matching search results without opening messages or
attachments. It stores a masked subject and any unambiguous amount. One Gmail
thread may cover several messages, and a receipt candidate is evidence only.

Private output lives under
`~/.config/cotutorial/google-pay/<vm>/docs/<account-prefix>/<year>/`.
Check the command exit code and status JSON before using the CSV files.
Exit 0 means the chosen views reached a recognized end. It does not certify
that Google displays every purchase. Exit 2 reports a block or incomplete
coverage, including unknown layouts, ambiguous references, unreadable rows or
the page limit (120 by default). A new run starts at the beginning, checkpoints
each page to a partial CSV and replaces a complete export only on success.
The combined evidence.csv is a review list. Do not sum it. Repeated source IDs
are counted once, while shared order references or matching dates and amounts
are flagged and retained for review across sources.

## Verification

The pytest suite exercises all five views with synthetic page responses.
Run `PYTHONPATH=src python tests/test_google_pay_scan.py` for the additional
browser integration check. It runs Chrome on the default
Twinerd target in an isolated test profile with locally intercepted test pages.
It exercises all five views, including a second overlapping page of payments.
A live signed-in Google account is outside the automated test scope.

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
