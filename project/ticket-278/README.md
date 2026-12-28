# Ticket 278: Atlas r6.39 O01 Gate B3 isolated offline Compose lab acceptance on 96a4391

- **ID**: ticket-278
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-28

## Goal and scope

Independent acceptance run of the hardened, isolated, offline Compose laboratory
(`compose.b3-lab.yml`, `infra/b3-lab/verify_compose_lab.py`) merged in PR `#354`
(`ticket-277`) on `origin/main @ 96a43917bb7643d8adde461dc96cdb37c1bb2215`,
closing the previously `NOT_RUN` Compose laboratory portion of **Atlas r6.39 `O01`
Gate `B3`** (`COTUTORIAL-CLOSURE.md`).

Scope is strictly limited to:
- `docs/ANALYSIS/ATLAS_R639_O01_B3_COMPOSE_LAB_ACCEPTANCE.md`
- `docs/ANALYSIS/atlas-r639-o01-b3-compose-lab-acceptance.report.json`
- `project/ticket-278/`

Zero edits to `compose.b3-lab.yml`, `infra/b3-lab/*`, product code, tests,
`cotutorial.zip`, `ticket/224`, or foreign worktree `ticket-273`.

## Acceptance criteria

- [x] AC-01: Hardening assertions on `compose.b3-lab.yml` confirm `network_mode: none`, `read_only: true`, `pull_policy: never`, `cap_drop: ["ALL"]`, `no-new-privileges:true`, `user: 1000:1000`, `pids_limit: 32`, `mem_limit: 201326592`, `cpus: 1`, read-only mounts only, and non-shell entrypoints for both `py-b3` and `node-b3`.
- [x] AC-02: `infra/b3-lab/verify_compose_lab.py --compose-file compose.b3-lab.yml` exits `0` with `"verdict": "MATCH"`, all `12/12` parity checks `true`, both arms `networkIsolated: true`, `executionAuthority: false`, `acceptanceGranted: false`, `productionGate: HOLD`.
- [x] AC-03: Reproducible Rust kernel SHA-256 `49240031db71cb1a23ad2e839abbe1128bd83c483ac5f551a87359d06e2be37d` and targeted governed `pytest -v -rs` (6 files post-PR `#354`) pass `69 passed, 102 subtests passed in 1.37s` (`0 failed`, `0 skipped`, `GOV-PASS`).
- [x] AC-04: PR `#348` (`tom-sapletta-com`) recorded distinctly as `manual-owner-override`, separate from `autonomous-validator-proof` (`#349–#354`). Zero machine-local absolute paths; `wellman check` and `./project/governance-check.sh` pass with 0 errors.

## Authorization & gates

- `SESSION_EXECUTION_AUTHORIZATION`: owner-authorized continuation of Atlas r6.39 `O01` Gate `B3` offline Compose acceptance in `cotutorial/cotutorial`.
- `canonical_atlas_ids_created`: `0`
- `execution_authority`: `false`
- `acceptance_granted`: `false`
- `auto_import`: `false`
- `production_gate`: `HOLD`

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
