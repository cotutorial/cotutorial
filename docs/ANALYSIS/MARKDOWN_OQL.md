---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "markdown-oql",
  "kind": "analysis",
  "version": 1,
  "title": "Preview and qualify a Markdown OQL tutorial",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-30",
  "source_revision": "608d6e4d892027b79e0ad4ccd06403dc952e7925",
  "priority": "P2",
  "evidence": ["repo://tests/test_markdown_oql.py", "repo://tests/fixtures/markdown_oql/Atlas-Qualification-CoTutorial.oql"]
}
---

# Preview and qualify a Markdown OQL tutorial

<!-- docs:section summary -->
Use this page as the input. CoTutorial passes one explicitly marked block to
the existing OQL compiler. Preview and JSON export work offline. Neither
authorizes execution.

<!-- docs:section details -->
## Import one OQL block from Markdown

```oql
VERSION: 6
SCENARIO: Evidence review
TASK inspect:
  NAME 'Review the evidence'
  PROBE needs_probe
```

From the repository root, use a CLI with `from-oql --markdown` support.
Choose a new output file. Inspect the preview, save the tutorial and plan it.

```bash
cotutorial from-oql --markdown docs/ANALYSIS/MARKDOWN_OQL.md --no-vm-probe
cotutorial from-oql --markdown docs/ANALYSIS/MARKDOWN_OQL.md --no-vm-probe --output tutorial.json --json
cotutorial plan tutorial.json
```

Use UTF-8. Start in column one with at least three backticks or tildes
and the exact label `oql`. Close with at least as many of the same character.
Prose, other languages, attributes, quoted and indented examples stay in the
document. Start OQL with `VERSION: 6`. For multiple eligible blocks, choose
one by position. Numbering starts at 1. `--block 2` selects the second. Missing, ambiguous,
unclosed or invalid input returns a diagnostic and exit code 2.

To compare a standalone `.oql`, use the same options and filename stem or
specify the same `--scenario-id`. Compare the saved files. Markdown adds
`source_provenance` with the version, block number, inclusive body lines
and SHA-256 digests of the document and exact body including line endings.
Changing prose leaves the plan hash intact. Markdown `--json` prints the
saved tutorial after URI validation. Standalone OQL retains its CLI metadata.

<!-- docs:section validation -->
## Local qualification of Markdown import

The tests at `608d6e4d892027b79e0ad4ccd06403dc952e7925` covered the handoff matrix.

| Cases | Observed result |
| --- | --- |
| MD01, MD10, MD12 | Matching previews, plans and JSON apart from provenance. Repeatable JSON round trip. |
| MD02 | Explicit selection preserved order and source lines. |
| MD03, MD04 | Missing or unclosed fences stopped import. |
| MD05, MD06 | Instructions in prose, other languages and nested examples were ignored. |
| MD07 | Digests matched the original multilingual text with mixed line endings. |
| MD08 | Bad syntax or versions left existing output untouched. |
| MD09 | Missing probes, write grants and human review retained their gates. |
| MD11 | Import invoked no model, probe, shell, VM, log export or network action. |

Lines 22–42 of `Atlas-Qualification-CoTutorial.md` matched the standalone
OQL byte for byte. Both produced plan hash
`af1756fa339da89768659104f8331454de6114d20d0ce50eac5390fd0802b374`
with `--no-vm-probe`. The fixture was only compiled and planned.
The source suite passed 1,488 tests and 138 subtests. All 9 Rust tests passed.
The 98 focused tests passed both with the fallback parser and with OQLOS.

<!-- docs:section risks -->
## Verify separately

Review the JSON and [operation rules](../OPERATIONS.md) first.
`--no-vm-probe` omits the optional VM step. Import rejects `--explain`,
`--twinerd-guide`, `--twinerd-demo`, `--uribus-out` and `--urtlog-state`.
Verification can perform real read probes and save results.

```bash
cotutorial verify tutorial.json
```

This example stops at `needs_probe` with exit code 1. Check the step result
even if the header says `ready`. Supply a reviewed probe separately.
Shell probes, writes and confirmations keep their existing requirements.
Independent acceptance remains pending.
