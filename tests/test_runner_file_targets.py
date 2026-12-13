from __future__ import annotations

from cotutorial import cli


def test_verify_markdown_target_has_actionable_error(tmp_path, capsys):
    target = tmp_path / "tutorial.md"
    target.write_text("# Demo tutorial\n\nRun the thing.\n", encoding="utf-8")

    assert cli.main(["verify", str(target)]) == 2

    captured = capsys.readouterr()
    assert "requires the JSON form" in captured.err
    assert "cotutorial generate --format json" in captured.err
    assert "JSONDecodeError" not in captured.err
