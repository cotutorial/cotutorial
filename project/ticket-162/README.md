# Ticket 162: Declare optional DNS adapter dependencies and document offline test boundaries

- **ID**: ticket-162
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-16

## Goal and scope

Make the DNS, HTTPS and browser dependencies of the optional cutover adapter
discoverable in package metadata. Install the local wheel with its `[dns]`
extra. Provision the reviewed Heyasa adapter, curllm with browser support,
a browser engine and any scoped authorizations separately.

The `[test]` extra includes dnspython so retry tests exercise its actual
exception classes. The offline acceptance suite also supports minimal CI
without a resolver. Its simulated delegation tests never query a DNS server.
The base package keeps its existing dependencies.

## Acceptance criteria

- [x] AC-01: Verify the base and optional requirements in built wheel metadata.
- [x] AC-02: Resolve the DNS extra and run the offline cutover tests.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 44/100 |
| Complexity | M |
| Estimated effort | 48 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

## Verification

Built the Linux CPython 3.13 wheel and installed its DNS and test extras
offline. Isolated Python confirmed that the base still requires only
uritime-uribus and the three adapter imports succeed. The local run passed
14 NL decision tests and all 28 cutover tests from ticket-160 at 36efeae.
No registrar, DNS or TLS writes were performed.
