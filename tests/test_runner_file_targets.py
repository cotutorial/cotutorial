from __future__ import annotations

import json
from io import BytesIO

import pytest

from cotutorial import cli, portal_sync, runner


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path / "cfg"))

    def unexpected(*args, **kwargs):
        pytest.fail("A file target must never reach credentials, the registry or generation.")

    monkeypatch.setattr(portal_sync, "_auth_headers", unexpected)
    monkeypatch.setattr(portal_sync.urllib.request, "urlopen", unexpected)
    monkeypatch.setattr(runner, "generate_tutorial", unexpected)


@pytest.mark.parametrize("command", [["plan"], ["verify"], ["run"], ["run", "--executor", "auto"],
        ["run", "--executor", "shell", "--yes", "--allow-shell-probes"]])
def test_missing_operation_never_reaches_a_service(command, offline, tmp_path, capsys):
    target = tmp_path / "private workspace" / "heyasa.tutorial.json"
    assert cli.main([*command, str(target)]) == 2
    captured = capsys.readouterr()
    assert "local tutorial" in captured.err
    assert str(target) not in captured.err
    assert not captured.out


@pytest.mark.parametrize("target", [
    "./absent", "../other/operation", "~/operations/demo.json",
    "tasks/heyasa.tutorial.json", "tasks/check", "my tutorials/local file.JSON",
    "operation.tutorial.json", "missing.json", "file:///missing.json", "C://work/missing",
    r"C:\tasks\private script.json", r"..\check", r"\\server\share\scenario",
])
def test_local_path_variants_fail_before_lookup(target, offline):
    with pytest.raises(runner.TutorialNotFoundError, match="local tutorial"):
        runner.run_tutorial(target)


@pytest.mark.parametrize("target", ["not-a-tutorial", "workflows", "dangling"])
def test_unusable_local_entry_is_never_an_id_or_prompt(target, offline, tmp_path):
    (tmp_path / "not-a-tutorial").write_text("[]", encoding="utf-8")
    (tmp_path / "workflows").mkdir()
    (tmp_path / "dangling").symlink_to(tmp_path / "absent")
    with pytest.raises(runner.TutorialNotFoundError, match="local tutorial"):
        runner.plan_tutorial(target)


def test_valid_local_file_is_resolved_before_lookup(offline, tmp_path):
    target = tmp_path / "my steps.json"
    target.write_text(json.dumps({
        "schema": "cotutorial.tutorial/v1", "id": "my-steps", "title": "Local check",
        "steps": [{"id": "inspect", "kind": "read", "actor": "machine", "title": "Read"}],
    }), encoding="utf-8")
    tutorial, waves = runner.plan_tutorial(str(target))
    assert tutorial.id == "my-steps" and [step["id"] for step in waves] == ["inspect"]


@pytest.mark.parametrize("target", [
    "my-check-v1.2", "https://api.cotutorial.com/v1/user/tutorials/my-check-v1.2",
])
def test_registry_ids_and_portal_links_still_resolve(target, monkeypatch):
    def lookup(req, **kwargs):
        assert req.full_url.endswith("/v1/user/tutorials/my-check-v1.2")
        return BytesIO(b'{"id":"my-check-v1.2"}')

    monkeypatch.setattr(portal_sync, "_auth_headers", lambda *_: {})
    monkeypatch.setattr(portal_sync.urllib.request, "urlopen", lookup)
    assert portal_sync.get_user_registry_tutorial(target)["id"] == "my-check-v1.2"


def test_an_intentional_sentence_can_still_generate(monkeypatch):
    sentence = "Check microphone input/output on Heyasa"
    monkeypatch.setattr(portal_sync, "_auth_headers", lambda *_: {})
    monkeypatch.setattr(portal_sync.urllib.request, "urlopen", lambda *a, **k: BytesIO(b"{}"))
    monkeypatch.setattr(runner, "generate_tutorial", lambda problem, **kw: problem)
    assert runner._resolve_tutorial(sentence) == sentence


def test_verify_markdown_target_has_actionable_error(tmp_path, capsys):
    target = tmp_path / "tutorial.md"
    target.write_text("# Demo tutorial\n\nRun the thing.\n", encoding="utf-8")

    assert cli.main(["verify", str(target)]) == 2

    captured = capsys.readouterr()
    assert "requires the JSON form" in captured.err
    assert "cotutorial generate --format json" in captured.err
    assert "JSONDecodeError" not in captured.err


def test_explicit_portal_id_with_json_extension(monkeypatch):
    def lookup(req, **kwargs):
        assert req.full_url.endswith("/v1/user/tutorials/scenario.json")
        return BytesIO(b'{"id":"scenario.json"}')

    monkeypatch.setattr(portal_sync, "_auth_headers", lambda *_: {})
    monkeypatch.setattr(portal_sync.urllib.request, "urlopen", lookup)
    doc = portal_sync.get_user_registry_tutorial("https://api.cotutorial.com/v1/user/tutorials/scenario.json")
    assert doc["id"] == "scenario.json"
