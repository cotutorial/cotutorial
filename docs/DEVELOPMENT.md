# Development, templates and the pinned wheel resources

This page covers local source development, built-in template changes and the
native/wheel artifacts that a stale installation can hide.

## Dependencies

`pyproject.toml` declares the required runtime dependencies by the published
distribution names:

- `uribus>=0.1.0` — record builder, query parser and TUI model;
- `uritime-urtlog>=0.4.3` — the governed UriBus runtime imported directly by
  the runner and gate modules.

The minimal install keeps the TUI out. Optional functionality is selected with
extras:

```bash
pip install .              # minimal: uribus + uritime-urtlog
pip install ".[tui]"       # adds twinerd-tui>=0.1.0
pip install ".[apifit]"    # adds apifit>=0.4.1 for the catalog preview
pip install ".[test]"      # pytest and dnspython
```

To prove a clean environment does not lean on a checkout path, install the wheel
into an empty virtualenv (with `COTUTORIAL_URIBUS_SRC` unset) and check:

```bash
python -m pip check
cotutorial query "select kind, count(*) as n from records group by kind" --format json
python -c "from uribus.query_api import query_request; print('uribus', 'urtlog ok')"
```

## Generate and verify the same artifact

`cotutorial generate` defaults to Markdown because it is the human-readable
tutorial. `cotutorial verify` needs the machine-readable form. Generate JSON
explicitly when the output will be verified:

```bash
cotutorial generate "operational problem" --template <id> --format json > tutorial.json
cotutorial verify ./tutorial.json
```

`plan` and `verify` still require a JSON tutorial when given a file. To turn a
Markdown source into that JSON, use the explicit import below.

## Import one OQL block from Markdown

This page doubles as an offline example. Its only scenario is the following
block. The other code snippets and all surrounding prose stay in the document.

```oql
VERSION: 6
SCENARIO: Evidence review
TASK inspect:
  NAME 'Review the evidence'
  PROBE needs_probe
```

From the repository root, preview the tutorial, save the same plan as JSON
and inspect its dependencies.

```bash
cotutorial from-oql --markdown docs/DEVELOPMENT.md --no-vm-probe
cotutorial from-oql --markdown docs/DEVELOPMENT.md --no-vm-probe --output tutorial.json --json
cotutorial plan tutorial.json
```

Use UTF-8. Start a fence in column one with at least three backticks or
tildes and the exact label `oql`. Close it with the same character repeated
at least as many times. The importer skips quoted and indented examples,
other languages and labels with extra attributes.
The first meaningful OQL line must declare `VERSION: 6`. With multiple OQL
blocks, select one by position, for example `--block 2` for the second.
Numbering starts at 1 and counts only eligible blocks. Missing, ambiguous,
unclosed or invalid input produces a diagnostic and exit code 2.

For a comparison with a standalone `.oql`, keep the same file stem and
options or set the same `--scenario-id` on both commands. Compare the
`--output` files. The extra `source_provenance` field identifies the OQL
version and block number. Its SHA-256 digests cover the whole file and
the exact block body, including its original line endings. The inclusive
line range excludes the fences. Editing prose changes the document digest
while leaving the plan hash intact.

With `--markdown`, `--json` prints the same tutorial as `--output` after URI
validation. The standalone `.oql` command keeps its existing CLI metadata.
The Markdown importer rejects `--explain`, `--twinerd-guide`,
`--twinerd-demo`, `--uribus-out` and `--urtlog-state`.

Import only compiles. It does not follow links, run probes, send text to a
model, start Twinerd or dispatch URI actions. `--no-vm-probe` omits the
optional VM check from the plan. Review the JSON and the
[operation rules](OPERATIONS.md) before separately choosing to verify it.
Verification can perform real read probes and record results.

```bash
cotutorial verify tutorial.json
```

This example deliberately stops at `needs_probe` with exit code 1. Check
the individual step result and exit code even if the run header says `ready`.
Supply a reviewed probe separately for real evidence. Shell probes, writes,
grants, human confirmation and independent acceptance retain their existing
requirements.

### Local qualification of Markdown import

Local checks on 2026-12-30 used source revision
`c03d2aec1681fda89502fc09382caf6dd871fb59` and the cases in
`tests/test_markdown_oql.py`. The comparison used `--no-vm-probe`,
matching file stems and the original UTF-8 bytes.

| Handoff cases | Observed result |
| --- | --- |
| MD01, MD10, MD12 | Matching preview, tutorial JSON apart from provenance, plan hash and waves. Repeatable output and JSON round trip. |
| MD02 | Two blocks required one valid selection. The selected task kept its source order and line numbers. |
| MD03, MD04 | Missing or unclosed fences stopped import before compilation. |
| MD05, MD06 | Prose, other languages, quoted, indented and nested examples supplied no instructions. |
| MD07 | Mixed newlines and multilingual text retained their source digests. |
| MD08 | Bad syntax or a version mismatch produced a diagnostic and preserved the previous output file. |
| MD09 | A missing probe remained unverified. A write still required a grant and final review remained human. |
| MD11 | No model, probe, shell, VM, log export or network action ran during import. |

The full suite passed 1,471 tests and 138 subtests. The focused run passed
114 tests. A separate run with the optional OQLOS parser passed 77 tests.
All 9 Rust kernel tests passed.

Lines 22–42 of `Atlas-Qualification-CoTutorial.md` matched the standalone
OQL byte for byte. The block's SHA-256 was
`3f88cb5eb231518f244760cb00f708c19dd1a9ee8c86aec7f3bf3a98e63c029b`.
Both inputs produced plan hash
`af1756fa339da89768659104f8331454de6114d20d0ce50eac5390fd0802b374`.
The fixture was only compiled and planned. Its standalone tutorial also
matched the one compiled on base `29eb3cb8fddabfd073fbc4c9e4c3b51ad2f3add0`.

The CLI example above was checked separately from the tests. Preview, JSON
and plan succeeded. Verification stopped with `needs_probe` and exit code 1.
The documentation format audit still reports missing metadata on this guide
and seven findings on older Atlas reports. The same findings appear when
checking these files on the base revision. Independent acceptance remains
pending.

## Built-in templates are wheel resources

`pyproject.toml` pins the template data as `sorust` resources:

```toml
[tool.sorust]
resources = ["data/builtin-templates.json", "data/uribus-scenarios.json"]
```

A release wheel contains a generated `cotutorial/sorust-artifacts.json` with a
SHA-256 entry for every packaged resource. The installed CLI reads those
packaged bytes; editing a checkout's `src/cotutorial/data/*.json` does not change
an already installed wheel, and that is intentional evidence for the released
artifact.

To exercise a new or changed built-in template, use one of these source-bound
paths:

1. **Source checkout with the in-tree kernel.** Build the Rust kernel once:

   ```bash
   cargo build --release --locked
   ```

   from `crates/cotutorial-kernel`, then run the source CLI and tests:

   ```bash
   PYTHONPATH=src python -m cotutorial.cli generate "..." --template <id> --format json
   PYTHONPATH=src python -m pytest -q tests/test_runner_file_targets.py
   ```

   The source loader accepts the in-tree `libcotutorial_kernel.so` when the
   packaged `sorust-artifacts.json` is absent.

2. **Rebuilt wheel.** From the primary checkout, rebuild the release artifact so
   the resource catalog and native library are pinned together, then install and
   exercise that wheel in an isolated venv:

   ```bash
   python -m build
   python -m pip install dist/cotutorial-*.whl
   cotutorial generate "..." --template <id> --format json
   ```

   A wheel built from a different checkout or a stale wheel cannot demonstrate a
   template change. The manifest is a release pin, not a mutable development
   cache.

## Native artifacts

`python -m pytest` imports `cotutorial` from `src/`; an installed wheel does not
replace that import path. Build the in-tree kernel before a test session. When
`COTUTORIAL_REQUIRE_WHEEL_ARTIFACTS=1` is set, source-dev mode is refused and the
test must use a wheel with a complete `sorust-artifacts.json`.
