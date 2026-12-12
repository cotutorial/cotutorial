"""Read-only SQL-subset query over cotutorial UriBus JSONL runs.

The parser and executor are owned by ``uribus.query``; cotutorial only
discovers its run files and adapts the CLI options. This keeps one grammar for
the package, the cotutorial CLI and the TUI.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

RUN_GLOB = "*.uribus.jsonl"


class QueryBackendUnavailable(RuntimeError):
    """The optional uritime-uribus query backend is not importable."""


def default_runs_dir() -> Path:
    override = os.environ.get("COTUTORIAL_RUNS_DIR", "").strip()
    return Path(override).expanduser() if override else Path.home() / ".config" / "cotutorial" / "runs"


def _import_backend() -> tuple[Any, Any, Any]:
    try:
        import uribus.query as query
        import uribus.records as records
        import uribus.tui as tui
    except ImportError:
        candidates: list[Path] = []
        configured = os.environ.get("COTUTORIAL_URIBUS_SRC", "").strip()
        if configured:
            candidates.append(Path(configured).expanduser())
        for parent in Path(__file__).resolve().parents:
            candidates.append(parent / "uritime" / "uribus" / "src")
        for candidate in candidates:
            if (candidate / "uribus" / "query.py").is_file():
                sys.path.insert(0, str(candidate))
                break
        try:
            import uribus.query as query
            import uribus.records as records
            import uribus.tui as tui
        except ImportError as exc:
            raise QueryBackendUnavailable(
                "cotutorial query requires the uritime-uribus package "
                "(install it or set COTUTORIAL_URIBUS_SRC to its src directory)"
            ) from exc
    return query, records, tui


def resolve_run_paths(*, runs_dir: str | Path | None = None) -> list[Path]:
    base = Path(runs_dir).expanduser() if runs_dir else default_runs_dir()
    if not base.exists():
        return []
    return sorted(base.glob(RUN_GLOB))


@dataclass(frozen=True)
class QueryOptions:
    format: str = "table"
    engine: str = "sqlite"
    limit: int | None = None
    run_id: str | None = None
    kind: Sequence[str] | None = None
    status: Sequence[str] | None = None
    stage: str | None = None
    source: str | None = None
    ticket: str | None = None
    repo: str | None = None
    since: str | None = None
    until: str | None = None
    text: str | None = None
    sort: str | None = None


def query_runs(
    sql: str = "select *",
    *,
    runs_dir: str | Path | None = None,
    options: QueryOptions | None = None,
    paths: Iterable[str | Path] | None = None,
) -> Any:
    """Execute the shared query over cotutorial run files and return its result."""
    selected_paths = [Path(path) for path in paths] if paths is not None else resolve_run_paths(runs_dir=runs_dir)
    if not selected_paths:
        raise FileNotFoundError(f"No {RUN_GLOB} files under {Path(runs_dir).expanduser() if runs_dir else default_runs_dir()}")
    query, _records, _tui = _import_backend()
    opts = options or QueryOptions()
    return query.query_paths(
        selected_paths,
        sql,
        engine=opts.engine,
        limit=opts.limit,
        run_id=opts.run_id,
        kind=list(opts.kind) if opts.kind else None,
        status=list(opts.status) if opts.status else None,
        stage=opts.stage,
        source=opts.source,
        ticket=opts.ticket,
        repo=opts.repo,
        since=opts.since,
        until=opts.until,
        text=opts.text,
        sort=opts.sort,
    )


def format_result(result: Any, fmt: str | None = None) -> str:
    query, _records, _tui = _import_backend()
    return query.format_rows(result.rows, fmt or "table")


def describe_runs(runs_dir: str | Path | None = None) -> dict[str, Any]:
    """Small read-only inventory used by doctor/query error messages."""
    paths = resolve_run_paths(runs_dir=runs_dir)
    _query, records, _tui = _import_backend()
    rows = records.read_records(paths, strict=False) if paths else []
    return {
        "runsDir": str(Path(runs_dir).expanduser() if runs_dir else default_runs_dir()),
        "files": [str(path) for path in paths],
        "recordCount": len(rows),
        "runIds": sorted({str(row.get("run_id")) for row in rows if row.get("run_id")}),
    }
