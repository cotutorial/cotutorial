# Ticket 337: Add cotutorial.md, Plesk DNSSEC/CF, MCP markdown_plan, and aftermarket helper

- **ID**: ticket-337
- **Owner**: antigravity (SESSION_EXECUTION_AUTHORIZATION from human request 2026-12-31)
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-31

## Goal and scope

Improve CoTutorial's domain/Plesk/registrar ergonomics based on live
`aftermarket.pl`, `premium.pl`, and Plesk Obsidian 18.0.83 execution:

1. Accept lowercase `cotutorial.md` alongside `COTUTORIAL.md` and
   `*.cotutorial.md` in `markdown_scenario.py`.
2. Add read-only `markdown_plan` tool in `mcp_server.py` (standard profile)
   following `wellmanifest/mcp` read/mutate separation.
3. Add `query_dns_ds` (`PLS-DNS-005`), `query_authoritative_tcp` (`PLS-DNS-006`),
   `PleskClient.get_mail_safe`, `list_cloudflaredns_domains`,
   `export_cloudflaredns_domain`, CLI subcommands (`dns-ds`, `dns-auth`,
   `cf-list`, `cf-export`), and optional `urirun-connector-plesk`
   `tls_dns_preflight` reuse in `plesk_panel.py`.
4. Add secret-free `registrar_aftermarket.py` helper with exact URL builders,
   Polish IDN-safe row parsing, `PLS-DNS-005` cutover guard, exclusive attempt
   marker, and `#mjp_cookie` / `elementFromPoint` JS helpers.

Note: `src/cotutorial/cli.py` shorthand (`cotutorial cotutorial.md`) is deferred
to a follow-up ticket after local `main` fast-forwards past merged
`ticket/322-markdown-oql`.

## Acceptance criteria

- [x] AC-01: Scope authorized by the human owner request on 2026-12-31.
- [x] AC-02: Lowercase `cotutorial.md` passes discovery and validation tests.
- [x] AC-03: `mcp_server.py` exposes read-only `markdown_plan` with `execution_authorized: false`.
- [x] AC-04: `plesk_panel.py` adds DNSSEC/AA probes, safe `/mail`, and `cloudflaredns` module helpers with unit tests.
- [x] AC-05: `registrar_aftermarket.py` enforces `PLS-DNS-005` and single-submit markers with unit tests.
- [x] AC-06: Focused pytest suite (`35 passed`) and `./project/governance-check.sh` (`GOV-PASS`) pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 64/100 |
| Complexity | L |
| Estimated effort | 69 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
