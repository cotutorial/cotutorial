"""Offline unit tests for safe *.cotutorial.md / COTUTORIAL.md discovery and validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cotutorial.markdown_scenario import (  # noqa: E402
    MarkdownScenarioError,
    discover_markdown_scenarios,
    is_supported_markdown_scenario,
    parse_markdown_scenario,
)
from cotutorial.runner import TutorialNotFoundError, plan_tutorial, run_tutorial, verify_tutorial  # noqa: E402


def _valid_plan(plan_id: str = "demo-plan") -> str:
    return json.dumps(
        {
            "schema": "cotutorial.tutorial/v1",
            "id": plan_id,
            "title": "Demo",
            "steps": [{"id": "check", "title": "Check", "actor": "machine", "kind": "read"}],
        }
    )


def test_supported_filenames_and_discovery(tmp_path: Path) -> None:
    (tmp_path / "01-analyze.cotutorial.md").write_text("# analyze\n\nDRAFT scenario.\n", encoding="utf-8")
    (tmp_path / "COTUTORIAL.md").write_text(f"# Host\n\n```json\n{_valid_plan()}\n```\n", encoding="utf-8")
    (tmp_path / "cotutorial.md").write_text(f"# Lower\n\n```json\n{_valid_plan('lower-plan')}\n```\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Not a scenario\n", encoding="utf-8")
    (tmp_path / ".cotutorial.md").write_text("# Missing stem\n", encoding="utf-8")

    assert is_supported_markdown_scenario("01-analyze.cotutorial.md")
    assert is_supported_markdown_scenario("COTUTORIAL.md")
    assert is_supported_markdown_scenario("cotutorial.md")
    assert not is_supported_markdown_scenario("README.md")
    assert not is_supported_markdown_scenario(".cotutorial.md")

    found = [p.name for p in discover_markdown_scenarios(tmp_path)]
    assert found == ["01-analyze.cotutorial.md", "COTUTORIAL.md", "cotutorial.md"]


def test_draft_markdown_scenario_is_never_executable(tmp_path: Path) -> None:
    draft = tmp_path / "01-analyze-session.cotutorial.md"
    draft.write_text(
        "# analyze-session\n\n"
        "DRAFT scenario.\n\n"
        "```bash\n"
        "echo SHOULD_NEVER_RUN\n"
        "```\n",
        encoding="utf-8",
    )
    res = parse_markdown_scenario(draft)
    assert res.kind == "draft_markdown"
    assert res.title == "analyze-session"
    assert res.plan is None
    assert res.execution_authorized is False

    with pytest.raises(MarkdownScenarioError):
        parse_markdown_scenario(draft, require_embedded_json=True)


def test_embedded_json_plan_validates_without_granting_authority(tmp_path: Path) -> None:
    doc = tmp_path / "COTUTORIAL.md"
    doc.write_text(
        "# Swap check\n\n"
        "```bash\necho narrative-only\n```\n\n"
        f"```json\n{_valid_plan('swap-check')}\n```\n",
        encoding="utf-8",
    )
    res = parse_markdown_scenario(doc, require_embedded_json=True)
    assert res.kind == "embedded_json_v1"
    assert res.plan is not None
    assert res.plan["id"] == "swap-check"
    assert res.execution_authorized is False


def test_rejects_multiple_json_blocks_bad_json_wrong_schema_and_missing_file(tmp_path: Path) -> None:
    multi = tmp_path / "multi.cotutorial.md"
    multi.write_text(
        f"# Multi\n\n```json\n{_valid_plan('a')}\n```\n\n```json\n{_valid_plan('b')}\n```\n",
        encoding="utf-8",
    )
    with pytest.raises(MarkdownScenarioError, match="at most one"):
        parse_markdown_scenario(multi)

    bad = tmp_path / "bad.cotutorial.md"
    bad.write_text("# Bad\n\n```json\n{not json}\n```\n", encoding="utf-8")
    with pytest.raises(MarkdownScenarioError, match="Invalid embedded JSON"):
        parse_markdown_scenario(bad)

    dup = tmp_path / "dup.cotutorial.md"
    dup.write_text('# Dup\n\n```json\n{"schema":"cotutorial.tutorial/v1","schema":"other","id":"x","steps":[{}]}\n```\n', encoding="utf-8")
    with pytest.raises(MarkdownScenarioError, match="Duplicate JSON key"):
        parse_markdown_scenario(dup)

    wrong = tmp_path / "wrong.cotutorial.md"
    wrong.write_text('# Wrong\n\n```json\n{"schema":"unknown/v1","id":"x","steps":[{}]}\n```\n', encoding="utf-8")
    with pytest.raises(MarkdownScenarioError, match="Unsupported plan schema"):
        parse_markdown_scenario(wrong)

    with pytest.raises(MarkdownScenarioError):
        parse_markdown_scenario(tmp_path / "missing.cotutorial.md")

    with pytest.raises(MarkdownScenarioError, match="Unsupported scenario filename"):
        parse_markdown_scenario(tmp_path / "plain.md")


def test_rejects_symlink_scenario_file(tmp_path: Path) -> None:
    target = tmp_path / "target.cotutorial.md"
    target.write_text("# Target\n", encoding="utf-8")
    link = tmp_path / "link.cotutorial.md"
    link.symlink_to(target)

    assert [p.name for p in discover_markdown_scenarios(tmp_path)] == ["target.cotutorial.md"]
    with pytest.raises(MarkdownScenarioError):
        parse_markdown_scenario(link)


@pytest.mark.parametrize(
    "document",
    [
        "# T\r\n```json\r\nPLAN\r\n```\r\n",  # saved on Windows
        "```JSON plan\nPLAN\n```\n",
        "~~~json\nPLAN\n~~~\n",
        "````markdown\n```json\n{}\n```\n````\n```json\nPLAN\n```\n",  # an example, then the plan
    ],
)
def test_plan_block_is_not_lost(tmp_path: Path, document: str) -> None:
    source = tmp_path / "a.cotutorial.md"
    source.write_bytes(document.replace("PLAN", _valid_plan()).encode())
    assert parse_markdown_scenario(source).kind == "embedded_json_v1"


@pytest.mark.parametrize(
    "document",
    [
        b"# \xff\xfe",
        b"```json\n" + _valid_plan().encode() + b"\n",  # never closed
        b"```json\n" + b"[" * 100_000 + b"\n```\n",
        b"```json\n" + _valid_plan().replace('"Demo"', "NaN").encode() + b"\n```\n",
        b'```json\n{"schema": "cotutorial.tutorial/v1", "id": "a", "steps": [1]}\n```\n',
    ],
)
def test_damaged_document_is_a_validation_error(tmp_path: Path, document: bytes) -> None:
    source = tmp_path / "a.cotutorial.md"
    source.write_bytes(document)
    with pytest.raises(MarkdownScenarioError):
        parse_markdown_scenario(source)


@pytest.fixture
def no_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a Markdown document must not reach a process, a model or the registry")

    monkeypatch.setattr("subprocess.Popen", refuse)
    monkeypatch.setattr("urllib.request.urlopen", refuse)
    monkeypatch.setattr("cotutorial.runner.generate_tutorial", refuse)
    monkeypatch.setattr("cotutorial.portal_sync.get_user_registry_tutorial", refuse)


def test_plan_reads_markdown_without_running_it(tmp_path: Path, no_side_effects: None) -> None:
    marker = tmp_path / "ran"
    plan = json.loads(_valid_plan())
    plan["steps"][0]["probe"] = {"type": "shell", "command": f"touch {marker}"}
    source = tmp_path / "COTUTORIAL.md"
    source.write_text(f"```bash\ntouch {marker}\n```\n```json\n{json.dumps(plan)}\n```\n", encoding="utf-8")

    tutorial, waves = plan_tutorial(str(source))
    assert tutorial.id == "demo-plan" and len(waves) == 1

    for call in (
        lambda: run_tutorial(str(source), yes=True, allow_shell_probes=True),
        lambda: verify_tutorial(str(source), allow_shell_probes=True),
    ):
        with pytest.raises(TutorialNotFoundError, match="cotutorial plan"):
            call()
    assert not marker.exists()


def test_plan_refuses_a_missing_draft_or_broken_document(tmp_path: Path, no_side_effects: None) -> None:
    draft = tmp_path / "draft.cotutorial.md"
    draft.write_text("# Draft\n", encoding="utf-8")
    cycle = tmp_path / "cycle.cotutorial.md"
    plan = json.loads(_valid_plan())
    plan["steps"][0]["depends_on"] = ["check"]
    cycle.write_text(f"```json\n{json.dumps(plan)}\n```\n", encoding="utf-8")
    for target in (draft, cycle, tmp_path / "missing.cotutorial.md", Path("missing.cotutorial.md")):
        with pytest.raises(TutorialNotFoundError):
            plan_tutorial(str(target))
