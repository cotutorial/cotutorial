---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "development",
  "kind": "information",
  "version": 1,
  "title": "Development, templates and the pinned wheel resources",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-30",
  "source_revision": "29eb3cb8fddabfd073fbc4c9e4c3b51ad2f3add0",
  "priority": "P2",
  "evidence": ["repo://pyproject.toml", "repo://tests/test_packaging_dependencies.py"]
}
---

# Development, templates and the pinned wheel resources

<!-- docs:section summary -->
A source checkout and an installed wheel can contain different template data.
Use the same revision for the source, native kernel and wheel under test.

<!-- docs:section details -->
## Dependencies

Python 3.11 or later is required. `uribus>=0.1.0` provides the record builder,
query parser and TUI model. The runner and gates import the governed runtime
from `uritime-urtlog>=0.4.3`. Use a project environment for source development.
Choose the relevant installation command inside that environment.

```bash
pip install .              # minimal, without the TUI
pip install ".[tui]"       # twinerd-tui>=0.1.0
pip install ".[apifit]"    # apifit>=0.4.1 for catalog previews
pip install ".[test]"      # pytest and dnspython
```

## Generate and verify the same artifact

`cotutorial generate` defaults to human-readable Markdown. Request JSON when
preparing a tutorial for verification. This example uses a built-in template
and keeps model calls disabled.

```bash
TEMPLATE_ID=heyasa2-preflight
cotutorial generate "example" --template "$TEMPLATE_ID" --no-llm --format json > tutorial.json
cotutorial plan tutorial.json
```

After reviewing the plan and permitted probes, run `cotutorial verify tutorial.json`
separately. Direct file inputs to `plan` and `verify` must be JSON. See
[importing an OQL block](../ANALYSIS/MARKDOWN_OQL.md) for a Markdown source.

## Built-in templates are wheel resources

`pyproject.toml` declares these resources for Sorust.

```toml
[tool.sorust]
resources = ["data/builtin-templates.json", "data/uribus-scenarios.json", "data/api-registry.json"]
```

Sorust records a SHA-256 digest for each packaged resource in
`cotutorial/sorust-artifacts.json`. Editing the checkout leaves installed bytes unchanged.

<!-- docs:section validation -->
## Native artifacts

For source tests, build the kernel with `cargo build --release --locked` in
`crates/cotutorial-kernel`. The loader accepts the in-tree `libcotutorial_kernel.so`
when the packaged manifest is absent. From the checkout root use the approved
Wellman executable in `$WELLMAN` and the project’s virtual environment.

```bash
PYTHONPATH=src "$WELLMAN" run --root "$PWD" -- python -m cotutorial.cli generate "example" --template "$TEMPLATE_ID" --no-llm --format json
"$WELLMAN" run --root "$PWD" -- python -m pytest -q tests/test_runner_file_targets.py
```

To test a rebuilt wheel, build from the selected checkout and install the
specific file in a fresh isolated environment. Unset `COTUTORIAL_URIBUS_SRC`
and check dependencies and imports outside the source tree.

```bash
"$WELLMAN" run --root "$PWD" -- python -m build
```

In that separate wheel environment, set `WHEEL` to the file's absolute path.

```bash
python -m pip install "$WHEEL"
python -m pip check
cotutorial query "select kind, count(*) as n from records group by kind" --format json
python -c "from uribus.query_api import query_request; import urtlog"
cotutorial generate "example" --template heyasa2-preflight --no-llm --format json
```

<!-- docs:section risks -->
## Avoid stale imports

Pytest uses `src/` by default. For wheel tests, use the wheel interpreter,
clear the pytest source path with `-o pythonpath=` and set
`COTUTORIAL_REQUIRE_WHEEL_ARTIFACTS=1` to reject source mode. If resources
differ, rebuild and retest the selected revision before drawing conclusions.
