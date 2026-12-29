# Ticket 310: Add bounded partitioned repo registries (`MAX_OPERATIONS = 64`)

- **ID**: ticket-310
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

- Refactored discovery/snapshot construction inside `src/cotutorial/repo_registry.py` (`_collect_discovered_repos`, `_build_registry_snapshot`) without changing `MAX_OPERATIONS = 64` or `build_repo_registry()` cap enforcement.
- Added `PARTITION_SCHEMA = "cotutorial.repo-registry-partition/v1"` and `build_partitioned_repo_registries()` packing complete repositories deterministically into `<= max_operations_per_partition` (`<= 64`) sealed ApiFit catalogs with verified full URI union, duplicate ID/URI rejection, oversized single-repo rejection, and HOLD invariants.
- Added 4 focused regression tests in `tests/test_repo_registry.py`.

## Acceptance criteria

- [x] AC-01: `ruff` and `tests/test_repo_registry.py` pass locally with `MAX_OPERATIONS = 64` strictly enforced.
