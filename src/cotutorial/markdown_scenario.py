"""Safe discovery and validation for *.cotutorial.md and COTUTORIAL.md files.

Read-only parser and validator: never executes Markdown prose, shell blocks,
LLM generation, or arbitrary paths.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SUPPORTED_SCHEMA = "cotutorial.tutorial/v1"
FENCED_JSON_RE = re.compile(r"^`{3}json[ \t]*\n(.*?)\n^`{3}[ \t]*$", re.MULTILINE | re.DOTALL)
SUPPORTED_SUFFIX = ".cotutorial.md"
SUPPORTED_FILENAMES = frozenset({"COTUTORIAL.md"})


class MarkdownScenarioError(ValueError):
    """Raised when a Markdown scenario path or payload fails validation."""


@dataclass(frozen=True)
class MarkdownScenarioResult:
    """Validated metadata for one Markdown scenario file."""

    path: Path
    kind: str  # "draft_markdown" or "embedded_json_v1"
    title: str | None
    plan: dict[str, Any] | None
    execution_authorized: bool = False


def is_supported_markdown_scenario(path: str | Path) -> bool:
    """Return True if path uses a supported CoTutorial Markdown filename."""
    name = Path(path).name
    return name in SUPPORTED_FILENAMES or (
        name.endswith(SUPPORTED_SUFFIX) and len(name) > len(SUPPORTED_SUFFIX)
    )


def discover_markdown_scenarios(directory: str | Path) -> list[Path]:
    """Return sorted supported *.cotutorial.md / COTUTORIAL.md files in one directory.

    Non-recursive and ignores symlinks so discovery stays bounded and safe.
    """
    root = Path(directory)
    if not root.is_dir() or root.is_symlink():
        raise MarkdownScenarioError("Scenario directory must be an existing non-symlink directory")
    found = [
        entry
        for entry in root.iterdir()
        if not entry.is_symlink() and entry.is_file() and is_supported_markdown_scenario(entry)
    ]
    return sorted(found, key=lambda item: item.name)


def _extract_title(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip() or None
    return None


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise MarkdownScenarioError(f"Duplicate JSON key: {key}")
        out[key] = value
    return out


def parse_markdown_scenario(
    path: str | Path,
    *,
    require_embedded_json: bool = False,
    max_bytes: int = 262_144,
) -> MarkdownScenarioResult:
    """Validate a supported Markdown scenario file without executing anything."""
    source = Path(path)
    if not is_supported_markdown_scenario(source):
        raise MarkdownScenarioError(f"Unsupported scenario filename: {source.name}")
    if source.is_symlink() or not source.is_file():
        raise MarkdownScenarioError(f"Scenario file must be an existing regular file: {source}")

    with source.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise MarkdownScenarioError("Scenario file exceeds size limit")

    text = raw.decode("utf-8")
    title = _extract_title(text)
    blocks = FENCED_JSON_RE.findall(text)

    if len(blocks) > 1:
        raise MarkdownScenarioError("Expected at most one fenced json plan block")

    if not blocks:
        if require_embedded_json:
            raise MarkdownScenarioError("Expected exactly one fenced json plan block")
        return MarkdownScenarioResult(
            path=source,
            kind="draft_markdown",
            title=title,
            plan=None,
            execution_authorized=False,
        )

    try:
        plan = json.loads(blocks[0], object_pairs_hook=_reject_duplicate_keys)
    except json.JSONDecodeError as exc:
        raise MarkdownScenarioError(f"Invalid embedded JSON plan: {exc}") from exc

    if not isinstance(plan, dict):
        raise MarkdownScenarioError("Embedded JSON plan must be an object")
    if plan.get("schema") != SUPPORTED_SCHEMA:
        raise MarkdownScenarioError(f"Unsupported plan schema: {plan.get('schema')!r}")
    if not isinstance(plan.get("id"), str) or not plan["id"].strip():
        raise MarkdownScenarioError("Embedded JSON plan requires a non-empty string id")
    if not isinstance(plan.get("steps"), list) or not plan["steps"]:
        raise MarkdownScenarioError("Embedded JSON plan requires a non-empty steps list")

    return MarkdownScenarioResult(
        path=source,
        kind="embedded_json_v1",
        title=title,
        plan=plan,
        execution_authorized=False,
    )
