# Ticket 022: Add multi-host/proxy CDP probing in twinerd_bridge and prepare v0.7.0 contract constants

- **ID**: ticket-022
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-08

## Goal and scope

1. Extend `src/cotutorial/twinerd_bridge.py` (`launch_vm_browser_with_cdp`) and `src/cotutorial/cli.py` (`--cdp-host`, `--cdp-proxy-url`) to probe CDP across configured proxy URLs, advertised VM `cdp_url` endpoints, custom hosts, and live `DevToolsActivePort` files, returning actionable `cdp_proxy_tunnel_cmd` and `fallback_uri` diagnostics when unreachable.
2. Prepare `CONTRACT_VERSION = "0.7.0"` in `src/cotutorial/contracts.py` and default fallback `"0.7.0"` in `src/cotutorial/models.py:probe_version()`.
3. Add coverage in `tests/test_uribus_runtime.py`.

## Acceptance criteria

- [x] AC-01: `launch_vm_browser_with_cdp()` probes proxy/target/`DevToolsActivePort` candidates and reports structured `cdp_diagnostics`.
- [x] AC-02: `contracts.CONTRACT_VERSION` and `models.probe_version()` default fallback reflect `0.7.0`.
- [x] AC-03: `cargo test`, isolated venv `pytest -q`, miniconda `python3 -m pytest -q`, `./project/governance-check.sh`, and `wellman check` pass.
