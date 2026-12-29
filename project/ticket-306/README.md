# Ticket 306: Support after-window external source flags in bottleneck-report compare-after

- **ID**: ticket-306
- **Owner**: agent:antigravity
- **Status**: IN_PROGRESS
- **Workflow state**: VALIDATION
- **Created**: 2026-12-29

## Goal and scope

Add `--after-readback-receipts`, `--after-urg-gaps`, `--after-urg-audits`, and `--after-planfile-tasks` flags to `cotutorial bottleneck-report --compare-after` in `src/cotutorial/cli.py` with fail-closed validation and CLI tests in `tests/test_bottleneck_report.py`.

## Acceptance criteria

- [x] AC-01: Same-cohort `--compare-after` using `--urg-audits` and `--after-urg-audits` passes for `--json` and `--markdown`, and `--after-*` without `--compare-after` fails closed with `after_source_flags_require_compare_after`.
