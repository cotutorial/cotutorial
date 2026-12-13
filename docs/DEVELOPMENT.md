# Development, templates and the pinned wheel resources

This page covers local source development, built-in template changes and the
native/wheel artifacts that a stale installation can hide.

## Generate and verify the same artifact

`cotutorial generate` defaults to Markdown because it is the human-readable
tutorial. `cotutorial verify` needs the machine-readable form. Generate JSON
explicitly when the output will be verified:

```bash
cotutorial generate "operational problem" --template <id> --format json > tutorial.json
cotutorial verify ./tutorial.json
```

A Markdown file is not a tutorial input. Passing one now fails with an
actionable message instead of a raw `JSONDecodeError`.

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
