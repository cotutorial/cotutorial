# Ticket 313: Discover `src/dockuri.json` v1 manifests in repo registry

- **ID**: ticket-313
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-29

## Goal and scope

Close `GAP-COTUTORIAL-REPO-REGISTRY-SRC-DOCKURI-DISCOVERY` (Atlas `r6.65` Wave 90): add `("src", "dockuri.json")` to `_DOCKURI_V1_MANIFEST_PATHS` in `src/cotutorial/repo_registry.py`, discovering the 11 `src/dockuri.json` v1 manifests (+54 unique URIs, `315 -> 369`, 0 collisions) while strictly preserving `MAX_OPERATIONS = 64`, URI deduplication, symlink rejection, `grants_execution_authority: false`, and `productionGate: HOLD`.

## Changes

- `src/cotutorial/repo_registry.py`: appended `("src", "dockuri.json")` to `_DOCKURI_V1_MANIFEST_PATHS`.
- `tests/test_repo_registry.py`: added 3 regression tests (`test_discovers_src_dockuri_v1_manifest_and_preserves_hold`, `test_src_dockuri_v1_deduplicates_with_operations_manifest`, `test_src_dockuri_v1_rejects_authority_grant_and_symlink`).

## Acceptance criteria

- [x] AC-01: `src/dockuri.json` v1 manifests discovered safely with deduplication, symlink rejection, authority-grant rejection, and `MAX_OPERATIONS = 64` preserved.

## Verification

- `PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 pytest --noconftest -q -o addopts="" -p no:wellmanifest_governance tests/test_repo_registry.py` (with primary built `libcotutorial_kernel.so`) → `50 passed in 1.94s`
- `PYTHONDONTWRITEBYTECODE=1 ./project/governance-check.sh` → `GOV-PASS: passed (0 errors, 0 warnings)`
- `wellman check` → `0 error(s), 6 warning(s)` (pre-existing warnings only)
- `ruff check` reported 21 pre-existing findings in untouched lines; 0 findings in the added lines.
