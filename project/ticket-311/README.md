# Ticket 311: add-partitioned-repo-registry-cli

- **ID**: ticket-311
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

Add `write_partitioned_repo_registries()` in `src/cotutorial/repo_registry.py` and CLI `--partitioned`, `--max-operations-per-partition`, and `--domain-name` flags to `cotutorial repo-registry` in `src/cotutorial/cli.py`, preserving `MAX_OPERATIONS = 64` strictly and keeping the non-partitioned output path unchanged.

## Acceptance criteria

- [x] AC-01: Bounded partition files and lightweight index manifest are written deterministically with `completeUnionVerified: true`, `executionAllowed: false`, and `productionGate: "HOLD"`, while cap bypass attempts fail with exit code 2.
- [x] AC-02: Invalid bundle schemas fail closed with `ValueError`.
