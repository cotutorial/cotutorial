# Ticket 308: Verify URG audit envelopes and evidence files in bottleneck CLI

- **ID**: ticket-308
- **Owner**: agent:codex
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-29

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION — the owner requested repair of the Atlas r6.58 findings on URG evidence integrity in CoTutorial. Scope covers the read-only CLI, its audit adapter, and regression tests.

## Acceptance criteria

- [x] AC-01 Preserve audit boundaries, join only explicitly bound criteria and validate the native report digest.
- [x] AC-02 Compare the exact version, task, ID, text digest and selected file bytes against independent input when requested.
- [x] AC-03 Cover embedded, external and comparison snapshots without changing legacy projections or granting acceptance.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 54 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->

## Verification

The 64 focused tests passed across test_bottleneck_report.py, test_bottleneck_urg_join.py and test_urg_audit_cli.py. The new tests cover mixed tasks, independent windows, duplicate IDs, alternate inputs and changed file bytes, versions and references. No owner data is included.

Full v1alpha1 reports retain both lists and must match the canonical report digest. Sparse legacy rows support projection only. For independent verification supply a trusted index and repeat the file option once per local evidence document.

```sh
cotutorial bottleneck-report --input window.json --urg-audits audit.json \
  --urg-evidence-index index.json --urg-evidence proof.json --json
```

The index is a JSON array with one object per criterion. Each entry supplies criterion, criterion_sha256, repo, path, sha256 and acceptance_granted set to false. The window scope and observation time must match the audit. Only explicitly named files are opened. For a comparison use --compare-after with --after-urg-audits, --after-urg-evidence-index and --after-urg-evidence for the second window. The caller establishes trust in each index independently. A verified file binding never grants acceptance.
