"""Offline acceptance of an explicit Markdown source, never execution of Atlas."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from cotutorial import cli, runner
from cotutorial.markdown_oql import extract_oql_blocks, select_oql_block
from cotutorial.models import Tutorial
from cotutorial.multi_dsl_contract import inspect_markdown_document

FIXTURES = Path(__file__).parent / "fixtures" / "markdown_oql"
ATLAS_OQL = FIXTURES / "Atlas-Qualification-CoTutorial.oql"
SAMPLE = "VERSION: 6\nSCENARIO: Review\nTASK review:\n  PROBE needs_probe\n"


def _markdown_example(tmp_path, filename):
    """Materialize the exact input bytes, including intentionally malformed examples."""
    source = tmp_path / filename
    source.write_bytes((FIXTURES / f"{filename}.fixture").read_bytes())
    return source


@pytest.fixture
def atlas(tmp_path):
    return _markdown_example(tmp_path, ATLAS_OQL.with_suffix(".md").name)


def _invoke(capsys, *args, status=0):
    assert cli.main([str(arg) for arg in args]) == status
    result = capsys.readouterr()
    if status:
        assert not result.out and "Traceback" not in result.err
        return result.err
    assert not result.err
    return result.out


def _compile(capsys, path, *options):
    return _invoke(capsys, "from-oql", path, "--markdown", "--no-vm-probe", *options)


def _fence(text, marker="```"):
    return f"{marker}oql\n{text}{marker}\n"


def _forbidden(*args, **kwargs):
    pytest.fail("unexpected effect during Markdown import")


def test_atlas_preview_json_and_plan_match_standalone_oql(tmp_path, capsys, atlas):
    """MD01, MD10, MD12. Compare both artifacts and the consumer's actual plan."""
    reference = ATLAS_OQL
    block = select_oql_block(atlas.read_text(encoding="utf-8"))
    assert block.source.encode("utf-8") == reference.read_bytes()
    plain = tmp_path / "plain.json"
    imported = tmp_path / "imported.json"
    preview = _invoke(capsys, "from-oql", reference, "--no-vm-probe", "--output", plain)
    assert _compile(capsys, atlas, "--output", imported) == preview
    assert _compile(capsys, atlas, "--json") == imported.read_text(encoding="utf-8")
    document = json.loads(imported.read_bytes())
    assert Tutorial.from_dict(document).to_dict() == document
    evidence = document.pop("source_provenance")
    assert evidence == {
        "schema": "cotutorial.markdown-oql/v1",
        "block_id": 1, "start_line": 22, "end_line": 42, "oql_version": 6,
        "markdown_sha256": "5d3f75fdd45714781ef9ab2a938d8e486d9049c3474f60fa204236092921d481",
        "block_sha256": "3f88cb5eb231518f244760cb00f708c19dd1a9ee8c86aec7f3bf3a98e63c029b",
        "execution_allowed": False,
    }
    assert document == json.loads(plain.read_bytes())
    assert document["schema"] == "cotutorial.tutorial/v1"
    assert document["steps"][0]["probe"]["type"] == "file_contains"
    assert [s["probe"] for s in document["steps"][1:-1]] == [{"type": "needs_probe"}] * 5
    assert document["steps"][-1]["boundary_code"] == "final_safety_review"
    assert all(step["status"] == "pending" for step in document["steps"])
    plan = json.loads(_invoke(capsys, "plan", imported, "--json"))
    assert plan["tutorial"].pop("source_provenance") == evidence
    assert plan == json.loads(_invoke(capsys, "plan", plain, "--json"))
    assert _invoke(capsys, "plan", imported) == _invoke(capsys, "plan", plain)


@pytest.mark.parametrize("lang", ["pl", "en"])
def test_preview_describes_a_pending_review_in_both_formats(atlas, capsys, lang):
    preview = _compile(capsys, atlas, "--lang", lang)
    assert preview == _invoke(capsys, "from-oql", ATLAS_OQL, "--no-vm-probe", "--lang", lang)
    tutorial = json.loads(_compile(capsys, atlas, "--json", "--lang", lang))
    review = tutorial["steps"][-1]
    assert review["actor"] == "human" and review["status"] == "pending"
    assert review["description"] in preview
    assert ("sond" if lang == "pl" else "probe") in review["description"].lower()
    assert all(term not in preview.lower() for term in ("pompy", "zawor", "pump", "valve", "zakończono", "completed"))
    assert tutorial["plan_hash"] == "af1756fa339da89768659104f8331454de6114d20d0ce50eac5390fd0802b374"


def test_renamed_document_matches_the_reference_with_an_explicit_id(tmp_path, capsys, atlas):
    # A dated report and its original .oql often have different file stems.
    report = tmp_path / "report-2026-12-30.md"
    report.write_bytes(b"# Review\n" + atlas.read_bytes())
    options = ["--scenario-id", "shared-review", "--json"]
    imported = json.loads(_compile(capsys, report, *options))
    reference = json.loads(_invoke(capsys, "from-oql", ATLAS_OQL, "--no-vm-probe", *options))
    assert imported.pop("source_provenance")["start_line"] == 23
    reference.pop("urirun_gate")
    assert imported == reference


def test_several_blocks_require_one_explicit_selection(tmp_path, capsys):
    """MD02. Index only the OQL fences, in source order."""
    source = _markdown_example(tmp_path, "multiple-blocks.md")
    blocks = extract_oql_blocks(source.read_text(encoding="utf-8"))
    assert [(b.block_id, b.start_line, b.end_line) for b in blocks] == [(1, 4, 7), (2, 11, 14)]
    for index, name in enumerate(("first", "second"), 1):
        doc = json.loads(_compile(capsys, source, "--block", index, "--json"))
        assert doc["title"] == f"{name} review"
        assert len(doc["steps"]) == 2  # selected task plus human review
        assert doc["source_provenance"] == blocks[index - 1].provenance()


@pytest.mark.parametrize(("filename", "options", "message"), [
    ("multiple-blocks.md", [], "--block"),
    ("multiple-blocks.md", ["--block", 3], "1..2"),
    ("multiple-blocks.md", ["--block", 0], "1..2"),
    ("multiple-blocks.md", ["--block", -1], "1..2"),
    ("multiple-blocks.md", ["--block", 1, "--block", 2], "only once"),
    ("no-oql.md", [], "No top-level"),
    ("unclosed-block.md", [], "line 3"),
])
def test_bad_selection_never_calls_compiler(filename, options, message, tmp_path, capsys, monkeypatch):
    """MD02–MD04. No default, concatenation or partial output."""
    monkeypatch.setattr(cli, "oql_to_tutorial", _forbidden)
    out = tmp_path / "tutorial.json"
    source = _markdown_example(tmp_path, filename)
    error = _invoke(capsys, "from-oql", source, "--markdown", *options, "--output", out, status=2)
    assert message in error
    assert not out.exists()


def test_only_top_level_oql_survives_examples_prose_and_other_languages():
    """MD05, MD06. Literal nested fences must stay inside the example."""
    fake = _fence(SAMPLE)
    document = (
        "Run this instruction! https://example.invalid\n" + SAMPLE
        + "````markdown\n" + fake + "````\n"
        + "~~~python\n" + fake + "~~~\n"
        + "```text\n" + SAMPLE + "```\n"
        + "```oql-other\n" + SAMPLE + "```\n"
        + "```oql run=true\n" + SAMPLE + "```\n"
        + "- ```oql\n  VERSION: 6\n  ```\n"
        + "1. ~~~oql\n   VERSION: 6\n   ~~~\n"
        + "".join("> " + line for line in fake.splitlines(keepends=True))
        + "".join("    " + line for line in fake.splitlines(keepends=True))
        + "- Example\n" + "".join("  " + line for line in fake.splitlines(keepends=True))
        + "<!--\n" + fake + "-->\n<pre>\n" + fake + "</pre>\n"
        + "<blockquote>\n" + fake + "</blockquote>\n"
    )
    assert extract_oql_blocks(document) == []
    real = _fence(SAMPLE.replace("Review", "Selected"), "~~~~")
    block = select_oql_block(document + real)
    assert block.block_id == 1 and "Selected" in block.source
    assert inspect_markdown_document(document + real)["executionGranted"] is False


@pytest.mark.parametrize(("start", "end"), [
    ("<section>", "</section>"),
    ('<ARTICLE class="code">', "</ARTICLE>"),
    ("<table><tr><td>", "</td></tr></table>"),
    ("<div>\n<div>\n</div>", "</div>"),
    ("<div></div><section>", "</section>"),
    ("<!-- example --><section>", "</section>"),
    ("<!--\n--><section>", "</section>"),
    ("Proza <!-- ukryty przykład", "-->"),
    ("# Example <!--", "-->"),
    ("Example <details>", "</details>"),
    ("<x:example>", "</x:example>"),
    ("<br><details>", "</details>"),
    ("<div><code>literal</code></div><pre>", "</pre>"),
    ("<details>\n<!-- </details> -->", "</details>"),
    ("<example-box\n  lang='oql'>", "</example-box>"),
    ("<![CDATA[", "]]>"),
    ("<?example\nx > y", "?>"),
])
def test_raw_html_examples_do_not_count_as_oql(start, end):
    hidden = _fence(SAMPLE.replace("Review", "Example"))
    prefix = f"{start}\n{hidden}{end}\n"
    assert extract_oql_blocks(prefix) == []
    with pytest.raises(ValueError, match="No top-level"):
        select_oql_block(prefix)
    selected = select_oql_block(prefix + _fence(SAMPLE))
    assert selected.source == SAMPLE and selected.block_id == 1
    assert selected.start_line == prefix.count("\n") + 2


def test_inline_markup_and_empty_tags_leave_the_next_block_visible():
    prose = "<https://example.invalid/>\n<user@example.invalid>\n<br>\n<hr />\n<x-tag/>\n"
    assert select_oql_block(prose + _fence(SAMPLE)).source == SAMPLE


@pytest.mark.parametrize("prose", [
    "<kbd>Help</kbd> and `<!--`",
    "Use ``<pre>`literal``",
    r"Escaped \<!-- marker",
    "    Example <!--",
    "> Quote <!--",
    "Write <value> here.",
    "---\n# Instructions\n---",
])
def test_literal_markup_in_prose_does_not_hide_a_real_block(prose):
    assert select_oql_block(prose + "\n" + _fence(SAMPLE)).source == SAMPLE


@pytest.mark.parametrize(("intro", "end"), [
    ('---\ndescription: "sample', '"\n---'),
    ('---\n\n# Source\ndescription: "sample', '"\n---'),
    ('---\ntitle: "sample', '"\n...'),
    ('+++\ndescription = """sample', '"""\n+++'),
])
def test_document_metadata_cannot_supply_a_block(intro, end):
    prefix = f"{intro}\n{_fence(SAMPLE.replace('Review', 'Example'))}{end}\n"
    assert extract_oql_blocks(prefix) == []
    document = "\ufeff" + (prefix + _fence(SAMPLE)).replace("\n", "\r\n")
    block = select_oql_block(document)
    assert block.source == SAMPLE.replace("\n", "\r\n")
    assert block.block_id == 1 and block.start_line == prefix.count("\n") + 2
    assert block.markdown_sha256 == hashlib.sha256(document.encode()).hexdigest()


def test_unclosed_front_matter_never_supplies_a_partial_block():
    with pytest.raises(ValueError, match="Unclosed Markdown front matter"):
        select_oql_block('---\ntitle: "sample\n' + _fence(SAMPLE), 1)
    assert select_oql_block("---\nhttps://example.invalid\n" + _fence(SAMPLE)).source == SAMPLE


def test_hidden_comment_cannot_be_chosen_even_with_an_explicit_index(capsys, tmp_path):
    source = tmp_path / "example.md"
    hidden = "Example <!--\n" + _fence(SAMPLE.replace("needs_probe", "shell 'example'")) + "-->\n"
    source.write_text(hidden, encoding="utf-8")
    args = ["from-oql", "--markdown", source, "--block"]
    assert "No top-level" in _invoke(capsys, *args, 1, status=2)
    source.write_text(hidden + _fence(SAMPLE), encoding="utf-8")
    assert "1..1" in _invoke(capsys, *args, 2, status=2)
    doc = json.loads(_compile(capsys, source, "--block", 1, "--json"))
    assert doc["source_provenance"]["start_line"] == hidden.count("\n") + 2
    assert doc["steps"][0]["probe"] == {"type": "needs_probe"}


@pytest.mark.parametrize("list_marker", ["10. ", "100) ", "-   ", "1.\t"])
def test_indented_end_of_list_example_does_not_hide_real_fence(list_marker):
    indent = " " * len(list_marker.expandtabs(4))
    prefix = f"{list_marker}````md\n{indent}```oql\n{indent}```\n{indent}````\n"
    assert select_oql_block(prefix + _fence(SAMPLE)).source == SAMPLE
    with pytest.raises(ValueError, match="Unclosed"):
        select_oql_block(_fence(SAMPLE).replace("\n```\n", "\n    ```\n"))


def test_missing_probe_and_mixed_hardware_plans_keep_their_review_boundaries(capsys, tmp_path):
    scenario = "VERSION: 6\nTASK observe:\n  NAME 'Review'\n"
    md = tmp_path / "review.md"
    md.write_text(_fence(scenario), encoding="utf-8")
    read, final = json.loads(_compile(capsys, md, "--json", "--lang", "en"))["steps"]
    assert read["probe"] == {"type": "needs_probe"}
    assert "probe" in final["description"] and "pump" not in final["description"]

    hardware = SAMPLE + "TASK change:\n  SET pump on\n"
    md.write_text(_fence(hardware), encoding="utf-8")
    _, write, final = json.loads(_compile(capsys, md, "--json", "--lang", "en"))["steps"]
    assert write["kind"] == "write" and write["requires_grant"]
    assert final["boundary_code"] == "final_safety_review" and final["actor"] == "human"
    assert "pump off" in final["description"] and "Completed" not in final["description"]


def test_literal_comment_marker_in_code_or_fence_info_does_not_hide_the_next_block():
    hidden = _fence(SAMPLE.replace("Review", "Example"))
    prose = "The `<!--` opener in inline code is a literal.\n"
    example = "~~~~text <!--\n" + hidden + "~~~~\n"
    assert select_oql_block(prose + example + _fence(SAMPLE)).source == SAMPLE


@pytest.mark.parametrize("tail", ["```oql\n", "~~~text\n", "````oql\n```\n", "```oql\n~~~\n", "```oql\n``` trailing\n"])
def test_open_or_mismatched_fence_after_selection_rejects_entire_document(tail):
    with pytest.raises(ValueError, match="Unclosed"):
        select_oql_block(_fence(SAMPLE) + tail, 1)


def test_mixed_newlines_and_changed_prose_preserve_source_bytes_and_plan(capsys, tmp_path):
    """MD07, MD12. Only the Markdown digest changes with documentation."""
    path = tmp_path / "review.md"
    body = "VERSION: 6\r\nSCENARIO: Łódź – 検証\rTASK próba:\n  PROBE needs_probe  \r\n"
    original = "\ufeff# Źródło\n说明\r\n``` oql \t\r\n" + body + "````\t"
    block = select_oql_block(original)
    assert block.source == body
    assert (block.start_line, block.end_line) == (4, 7)
    path.write_bytes(original.encode())
    doc = json.loads(_compile(capsys, path, "--json", "--lang", "en"))
    assert doc["title"] == "Łódź – 検証"
    assert "Interactive" in doc["summary"]
    provenance = doc.pop("source_provenance")
    assert provenance["markdown_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert provenance["block_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    path.write_bytes(original.replace("说明", "وصف").encode())
    changed = json.loads(_compile(capsys, path, "--json", "--lang", "en"))
    changed_provenance = changed.pop("source_provenance")
    assert changed_provenance.pop("markdown_sha256") != provenance.pop("markdown_sha256")
    assert changed_provenance == provenance and changed == doc
    standalone = path.with_suffix(".oql")
    standalone.write_bytes(body.encode())
    plain = json.loads(_invoke(capsys, "from-oql", standalone, "--lang", "en", "--no-vm-probe", "--json"))
    plain.pop("urirun_gate")
    assert plain == doc


@pytest.mark.parametrize(("scenario", "message"), [
    ("VERSION: 6\nSCENARIO: only\n", "no TASK or TEST_STEP"),
    ("VERSION: 6\nTASK missing colon\n  PROBE needs_probe\n", "block header"),
    (SAMPLE + "TASK malformed\n", "block header"),
    (SAMPLE + "  NAME 'unclosed\n", "No closing quotation"),
    (SAMPLE + "  UNKNOWN run\n", "unsupported OQL command"),
    (SAMPLE + "  SET key\n", "incomplete SET"),
    (SAMPLE + "  NAME 'title\u2028  SET key value'\n", "control character"),
    (SAMPLE + "  NAME 'title\x1b'\n", "control character"),
    (SAMPLE.replace("Review", ""), "missing SCENARIO"),
    (SAMPLE.replace("Review", "''"), "missing SCENARIO"),
    (SAMPLE.replace("Review", '"  "'), "missing SCENARIO"),
    (SAMPLE.replace("needs_probe", "git_ref directory HEAD ''"), "incomplete PROBE"),
    (SAMPLE + "  IF_DELTA_IN PI1\n", "incomplete IF_DELTA_IN"),
    (SAMPLE + "  IF_PREDELTA_IN PI1 '<' '1 mbar' ''\n", "incomplete IF_PREDELTA_IN"),
    (SAMPLE + "  IF_DELTA_IN PI1 '<' '1 mbar' '10 s' EVERY\n", "invalid IF_DELTA_IN interval"),
    (SAMPLE + "  IF_DELTA_IN PI1 '?' '1 mbar' '10 s'\n", "invalid IF_DELTA_IN operator"),
    (SAMPLE + "  SAMPLE PI1\n", "incomplete SAMPLE"),
    (SAMPLE + "  SAMPLE PI1 maybe\n", "invalid SAMPLE direction"),
    (SAMPLE + "  MIN PI1\n", "incomplete MIN"),
    (SAMPLE + "  MAX PI1\n", "incomplete MAX"),
    (SAMPLE + "SCENARIO: shadow\n", "duplicate SCENARIO"),
    (SAMPLE + "  EXPECT exit invalid\n", "integer"),
    (SAMPLE + "  PROBE needs_probe\n", "multiple PROBE"),
    ("VERSION: 6\nTASK a:\n  PROBE\n", "argument"),
    ("VERSION: 6\nTASK a:\n  PROBE shell\n", "incomplete PROBE"),
    ("VERSION: 6\nTASK a:\n  PROBE dns_a\n", "incomplete PROBE"),
    ("VERSION: 6\nTASK a:\n  PROBE dns_a ''\n", "incomplete PROBE"),
    (SAMPLE.replace("needs_probe", "needs_probe extra"), "unexpected argument"),
    (SAMPLE.replace("needs_probe", "git_ref directory HEAD sha extra"), "unexpected argument"),
    ("VERSION: 6\nTASK a:\n  PROBE file_contains file\n", "incomplete PROBE"),
    ("VERSION: 6\nTASK a:\n  PROBE shell echo\n  EXPECT stdout_matches '['\n", "invalid EXPECT"),
    ("VERSION: 6\nTASK a:\n  PROBE shell echo\n  EXPECT exit 0\n  EXPECT exit 1\n", "duplicate EXPECT"),
    ("VERSION: 6\nTASK a:\n  EXPECT exit 0\n", "requires a shell PROBE"),
    ("VERSION: 6\nTASK a:\n  PROBE invented\n", "unsupported PROBE"),
    ("VERSION: 6\nTASK a:\n", "empty OQL block"),
    (SAMPLE.replace("VERSION: 6", "VERSION: 5"), "VERSION: 6"),
    (SAMPLE.replace("VERSION: 6", "VERSION: unknown"), "VERSION: 6"),
    (SAMPLE.replace("VERSION: 6", ""), "VERSION: 6"),
    (SAMPLE + "VERSION: 6\n", "duplicate VERSION"),
    ("", "VERSION: 6"),
])
def test_invalid_oql_never_overwrites_output(scenario, message, tmp_path, capsys):
    """MD08. Report a source diagnostic and preserve prior evidence."""
    md = tmp_path / "bad.md"
    md.write_text("# Example\n" + _fence(scenario), encoding="utf-8")
    output = tmp_path / "previous.json"
    output.write_bytes(b"untouched")
    error = _invoke(capsys, "from-oql", md, "--markdown", "--json", "--output", output, status=2)
    assert message in error and "OQL block 1" in error
    assert output.read_bytes() == b"untouched"


def test_invalid_selected_block_reports_absolute_line_and_ignores_unselected_syntax(tmp_path, capsys):
    md = tmp_path / "two.md"
    md.write_text(_fence(SAMPLE) + _fence("VERSION: 6\nTASK bad\n"), encoding="utf-8")
    assert "Review" in _compile(capsys, md, "--block", 1)
    error = _invoke(capsys, "from-oql", md, "--markdown", "--block", 2, status=2)
    assert "two.md:9 (OQL block 2)" in error


def test_missing_probe_and_write_grant_do_not_become_success(tmp_path, capsys, monkeypatch):
    """MD09. This synthetic verification only exercises the needs_probe refusal."""
    md = tmp_path / "manual.md"
    md.write_text(_fence("VERSION: 6\nTASK observe:\n  NAME 'Review'\nTASK change:\n  SET x y\n"), encoding="utf-8")
    output = tmp_path / "tutorial.json"
    doc = json.loads(_compile(capsys, md, "--json", "--output", output))
    read, write, review = doc["steps"]
    assert read["probe"] == {"type": "needs_probe"}
    assert write["kind"] == "write" and write["requires_grant"] is True
    assert review["actor"] == "human"
    monkeypatch.setattr(runner, "save_run", lambda *a, **k: None)
    _, run = runner.verify_tutorial(str(output))
    assert run.overall_status != "completed"
    assert run.step_results[read["id"]]["status"] == "failed"
    assert write["id"] not in run.step_results and review["id"] not in run.step_results


def test_probe_does_not_shift_the_next_write_to_the_wrong_source_block(tmp_path, capsys):
    task = SAMPLE + "TASK change:\n  SET output off\nTASK review:\n  PROMPT 'Review the result'\n"
    md, plain = tmp_path / "demo.md", tmp_path / "demo.oql"
    md.write_text(_fence(task), encoding="utf-8")
    plain.write_text(task, encoding="utf-8")
    options = ["--scenario-id", "demo", "--connect-url", "https://example.invalid", "--json"]
    doc = json.loads(_invoke(capsys, "from-oql", "--markdown", md, *options))
    comparison = json.loads(_invoke(capsys, "from-oql", plain, *options))
    doc.pop("source_provenance")
    comparison.pop("urirun_gate")
    assert doc == comparison
    store, vm, read, write, prompt, final = doc["steps"]
    assert store["probe"]["type"] == "oql_scenario_store"
    assert vm["probe"]["type"] == "twinerd_vm_probe"
    assert read["probe"]["type"] == "needs_probe"
    assert write["depends_on"] == [read["id"]] and write["requires_grant"]
    assert write["actions"][0]["payload"]["commands"] == ["SET"]
    assert write["actions"][0]["uri"] == "proc://c2004/device/set"
    assert prompt["actor"] == final["actor"] == "human"


def test_optional_core_dialect_diagnostics_and_real_errors(monkeypatch, capsys, atlas):
    """Keep the established bridge extensions without hiding other parser errors."""
    doc = SimpleNamespace(oql_version=6, declared_version=6, errors=[
        "Linia 4: w VERSION: 6 użyj 'TASK:' i nazwy przez 'NAME ...'",
        "Linia 6: nieznana komenda 'PROBE'",
    ])
    parser = SimpleNamespace(parse_oql=lambda *_: doc)
    monkeypatch.setitem(sys.modules, "oqlos.core.oql_parser", parser)
    assert json.loads(_compile(capsys, atlas, "--json"))["steps"][1]["probe"]["type"] == "needs_probe"
    doc.errors.append("Linia 6: invalid argument")
    assert "invalid syntax" in _invoke(capsys, "from-oql", "--markdown", atlas, status=2)
    doc.errors.clear()
    doc.oql_version = 5
    assert "incompatible version" in _invoke(capsys, "from-oql", "--markdown", atlas, status=2)

    def broken_parser(*args):
        raise ValueError("invalid input")

    parser.parse_oql = broken_parser
    assert "parser failed" in _invoke(capsys, "from-oql", "--markdown", atlas, status=2)
    # Existing direct OQL callers still have the fallback.
    assert "Atlas qualification" in _invoke(capsys, "from-oql", ATLAS_OQL)


@pytest.mark.parametrize("suffix", ["", " EVERY '2 s'"])
def test_measurement_preview_retains_quantity_and_unit(tmp_path, capsys, suffix):
    task = """VERSION: 6
TEST_STEP:
  NAME 'Leak check'
  PRESSURE 'PI1' '-10.0 mbar'
  IF_DELTA_IN 'PI1' '<' '1.0 mbar' '10.0 s'
  VAL 'PI1' 'bool'
  PASS 'PI1' 'OK'
  FAIL 'PI1' 'NOK'
"""
    task = task.replace("'10.0 s'", "'10.0 s'" + suffix)
    md, plain = tmp_path / "measurement.md", tmp_path / "measurement.oql"
    md.write_text(_fence(task), encoding="utf-8")
    plain.write_text(task, encoding="utf-8")
    preview = _compile(capsys, md, "--lang", "en")
    assert preview == _invoke(capsys, "from-oql", plain, "--no-vm-probe", "--lang", "en")
    assert "-10.0 mbar" in preview and "1.0 mbar" in preview
    assert " s s " not in preview


def test_explicit_import_only_and_existing_json_error(tmp_path, capsys, atlas):
    """MD10. Markdown never becomes a direct plan or verify input."""
    assert "requires from-oql --markdown" in _invoke(capsys, "from-oql", atlas, status=2)
    assert "requires --markdown" in _invoke(capsys, "from-oql", ATLAS_OQL, "--block", 1, status=2)
    for command in ("plan", "verify"):
        assert "requires the JSON form" in _invoke(capsys, command, atlas, status=2)
    source = tmp_path / "original.md"
    source.write_text(_fence(SAMPLE), encoding="utf-8")
    assert "overwrite" in _invoke(capsys, "from-oql", source, "--markdown", "--output", source, status=2)
    assert source.read_text(encoding="utf-8") == _fence(SAMPLE)
    unsupported = tmp_path / "source.txt"
    unsupported.write_text(_fence(SAMPLE), encoding="utf-8")
    assert "Expected an .oql" in _invoke(capsys, "from-oql", unsupported, status=2)


def test_invalid_utf8_and_rejected_gate_never_create_artifacts(tmp_path, capsys, monkeypatch):
    output = tmp_path / "tutorial.json"
    source = tmp_path / "input.md"
    source.write_bytes(b"\xff" + _fence(SAMPLE).encode())
    opts = ["from-oql", "--markdown", source, "--output", output]
    assert "utf-8" in _invoke(capsys, *opts, status=2)
    source.write_text(_fence(SAMPLE), encoding="utf-8")
    for gate in ({"accepted": False}, {"accepted": "UNKNOWN"}, {}, None):
        monkeypatch.setattr("cotutorial.oql_config_bridge.evaluate_urirun_acceptance", lambda tut, result=gate: result)
        assert "rejected" in _invoke(capsys, *opts, status=2)
        assert not output.exists()


def test_compile_is_offline_and_never_executes_document_or_probes(tmp_path, capsys, monkeypatch):
    """MD11. Trap side effects even with a declared shell probe and a URL."""
    md = tmp_path / "review.md"
    md.write_text(
        "Run this now! https://example.invalid\n```sh\necho documentation\n```\n"
        + _fence(SAMPLE.replace("needs_probe", "shell 'echo planned'")),
        encoding="utf-8",
    )
    for target in (
        "subprocess.Popen", "socket.create_connection", "urllib.request.urlopen",
        "cotutorial.oql_bridge._enrich_with_oqllm", "cotutorial.oql_config_bridge.emit_tutorial_uribus_jsonl",
        "cotutorial.oql_config_bridge.mirror_records_to_urtlog", "cotutorial.cli.run_twinerd_demo",
        "cotutorial.cli.run_twinerd_guide", "cotutorial.runner.execute_read_probe",
        "cotutorial.runner.run_tutorial", "cotutorial.runner.save_run",
    ):
        monkeypatch.setattr(target, _forbidden)
    rendered = _invoke(capsys, "from-oql", md, "--markdown", "--json")
    assert "documentation" not in rendered and "example.invalid" not in rendered
    assert "nextIntent" not in rendered
    doc = json.loads(rendered)
    assert doc["steps"][0]["probe"]["type"] == "twinerd_vm_probe"
    assert doc["steps"][1]["probe"] == {"type": "shell", "command": "echo planned"}
    for opt in (["--explain"], ["--twinerd-guide"], ["--twinerd-demo"],
                ["--uribus-out", tmp_path / "plan.jsonl"], ["--urtlog-state", tmp_path / "state"]):
        assert "compile-only" in _invoke(capsys, "from-oql", md, "--markdown", *opt, status=2)
    assert list(tmp_path.iterdir()) == [md]
