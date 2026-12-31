---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "markdown-oql",
  "kind": "analysis",
  "version": 2,
  "title": "Preview and qualify a Markdown OQL tutorial",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-30",
  "source_revision": "4d0088aa0a78f7b90175f7fe55c70e0920dd39fb",
  "priority": "P2",
  "evidence": ["repo://tests/test_markdown_oql.py", "repo://tests/fixtures/markdown_oql/Atlas-Qualification-CoTutorial.oql"]
}
---

# Preview and qualify a Markdown OQL tutorial

<!-- docs:section summary -->
CoTutorial compiles one explicit block offline. Preview and JSON export
grant no execution rights.

<!-- docs:section details -->
## Import one OQL block from Markdown

```oql
VERSION: 6
SCENARIO: Evidence review
TASK inspect:
  NAME 'Review the evidence'
  PROBE needs_probe
```

From the repository root, preview this page, save to a new file and plan.

```bash
cotutorial from-oql --markdown docs/ANALYSIS/MARKDOWN_OQL.md --no-vm-probe
cotutorial from-oql --markdown docs/ANALYSIS/MARKDOWN_OQL.md --no-vm-probe --output tutorial.json --json
cotutorial plan tutorial.json
```

In UTF-8, start at column one with three or more backticks or tildes
and exactly `oql`. Close with at least as many matching characters.
Use `VERSION: 6`. Multiple eligible blocks require selection.
`--block 2` selects the second, counting from 1.

Prose, other languages, attributes, lists, quotes, indented examples,
raw HTML and comments are documentation. Inline code containing `<!--`
leaves subsequent blocks visible. Pair initial front matter delimiters
(`---` or `+++`). Metadata is skipped.

Missing, ambiguous, unclosed or invalid input produces diagnostics and
exit 2. Syntax errors identify block and line. For `PROBE git_ref`,
omit the expected revision to check existence. Empty revisions fail.

Compare saved JSON using identical options and filename stems or matching
`--scenario-id`. Markdown adds `source_provenance` with version, block
number, inclusive lines and SHA-256 of document and body including line
endings. Prose changes preserve the plan hash. Markdown `--json` prints
the URI-validated tutorial. Standalone OQL retains its CLI metadata.

<!-- docs:section validation -->
## Local qualification of Markdown import

The tests at `4d0088aa0a78f7b90175f7fe55c70e0920dd39fb` covered the handoff matrix.

| Cases | Observed result |
| --- | --- |
| MD01, MD10, MD12 | Matching previews, plans and JSON apart from provenance. Repeatable JSON round trip. |
| MD02 | Explicit selection preserved order and source lines. |
| MD03, MD04 | Missing or unclosed fences stopped import. |
| MD05, MD06 | Prose, other languages, metadata, comments and nested examples stayed outside the numbered blocks. |
| MD07 | Digests matched the original multilingual text with mixed line endings. |
| MD08 | Bad syntax or versions left existing output untouched. |
| MD09 | Missing probes, write grants and human review retained their gates. |
| MD11 | Import invoked no model, probe, shell, VM, log export or network action. |

Lines 22–42 of `Atlas-Qualification-CoTutorial.md` matched standalone
OQL byte-for-byte. Both plans had hash
`af1756fa339da89768659104f8331454de6114d20d0ce50eac5390fd0802b374`
with `--no-vm-probe`. No fixture steps ran.
The first queue stress run left 21 tasks pending. All 202 completed
within the unchanged timeout on rerun (1,521 tests, 138 subtests passed).
All 9 Rust tests passed. Each parser passed 131 focused tests
(fallback and OQLOS).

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
