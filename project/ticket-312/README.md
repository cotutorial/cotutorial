# Ticket 312: add-partitioned-repo-registry-markdown-renderer-and-cli-flag

- **ID**: ticket-312
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

Add `render_partitioned_repo_registry_markdown()` in `src/cotutorial/repo_registry.py` and `--markdown` on `cotutorial repo-registry --partitioned` in `src/cotutorial/cli.py` (Atlas r6.64 `READBACK-EFFICIENCY.md` item 3).

## Acceptance criteria

- [x] AC-01: Deterministic read-only Markdown output with single-pass escaping and `productionGate: HOLD`.
- [x] AC-02: `--markdown` requires `--partitioned`, is mutually exclusive with `--json`, and invalid schemas fail closed with `ValueError`.
