# Ticket 064: Make the OQLLM config-fallback test hermetic (no host OQLLM credentials) so it passes in offline CI

- **ID**: ticket-064
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-10

## Goal and scope

`tests/test_oql_config_bridge.py::test_nl_config_to_oql_patch_uses_oqllm_fallback_when_needed`
mocks `_chat_completion_json`, but `_oqllm_config_fallback` only calls it when an API key,
host OQLLM credentials (`~/.config/oqllm/credentials.json`) or a base URL exist. It therefore
passed only on a host with OQLLM credentials and failed in the offline OneDev executor
(subactor/onedev-agent ticket-1164), raising "Nie rozpoznano żadnych zmian parametrów SET".

The test now passes an explicit `oqllm_api_key` and stubs `resolve_oqllm_token`, so it
neither depends on nor reads host credentials. Product code is unchanged.

## Acceptance criteria

- [x] AC-01: The test passes with no OQLLM credentials (offline OneDev executor image).
- [x] AC-02: The full cotutorial suite passes there with the ticket-1164 profile command.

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
| Estimated effort | 44 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
