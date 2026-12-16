# Ticket 167: Unify CoTutorial ask with local MCP and check the Heyasa2 release safely in Polish and English

- **ID**: ticket-167
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-16

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. Use cotutorial ask for Heyasa server work, fix intent misrouting, expose a local MCP profile and verify the current WellManifest NL contracts. No server mutations or credential access through these tools.

## Acceptance criteria

- [x] AC-01: Keep the CLI and local MCP planner in sync, with inert decisions and explicit effect boundaries.
- [x] AC-02: Register a repeatable Heyasa diagnostic scenario with explicit DNS, TLS, page, health and private session checks.
- [x] AC-03: Exercise PL and EN via stdio, validate the NL schemas and verify the installed local profile.
- [x] AC-04: Continue the server diagnostic through a local artifact integrity check and report exact binding availability without granting activation.
- [x] AC-05: Preserve independent HTTPS probe results when a single route fails in transport and verify the installed MCP path.

## Local usage

Use `cotutorial ask "Sprawdź wdrożenie Heyasa2 na apk.heyasa.com" --plan --json` for an offline recommendation. Omit `--plan` to check the fixed public host. Exit 2 indicates a blocked or incomplete result. A request to publish provides a checklist for the deployment controller. Authenticated checks remain separate.

Configure a stdio client to launch `cotutorial mcp --local`. Use `cotutorial_ask` with a query to receive an inert proposal. Approved read calls can use the returned `next_tool` name and arguments. Only `cotutorial_heyasa_status` contacts the registered host.

For offline verification use `cotutorial ask "Sprawdź pakiet Heyasa2"` or `cotutorial_heyasa_preflight` with scope `package`. Add “i powiązanie” to the Polish request or use scope `deployment` (the default) to inspect the production registry too. The latter requires separate controller review even if an entry exists. The local profile `heyasa2-release.json` in the CoTutorial config directory takes `target`, absolute `artifact` and `registry` paths, and the trusted SHA-256 values `sha256` for the archive and `manifestSha` for SHA256SUMS. Source both digests from the reviewed release record. Never take paths or digests from a chat request. Export the local menu with `cotutorial catalog --format menu`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 80/100 |
| Complexity | L |
| Estimated effort | 104 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
