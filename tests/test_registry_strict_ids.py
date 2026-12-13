"""Registry ids and command names survive redaction; an unknown id fails closed (073)."""

from __future__ import annotations

import pytest

from cotutorial import cli, redact_secrets, runner
from cotutorial.portal_sync import _redact_command, _redact_obj


def test_command_name_survives_redaction() -> None:
    # `plesk-keygen-api-vault` holds an `sk-` fragment that redaction rewrote into
    # `ple[REDACTED:API_KEY]`, which made every stored run die with exit 127.
    redacted = _redact_obj({"id": "step-1", "command": "plesk-keygen-api-vault --dry-run"})
    assert redacted["id"] == "step-1"
    assert redacted["command"].startswith("plesk-keygen-api-vault")
    assert "--dry-run" in redacted["command"]


def test_secret_arguments_are_still_redacted() -> None:
    redacted = _redact_command("curl -H 'X-API-Key: sk-abcdef0123456789' https://example.test")
    assert redacted.startswith("curl")
    assert "sk-abcdef0123456789" not in redacted


def test_identity_keys_are_never_redacted() -> None:
    redacted = _redact_obj({"id": "plesk-access-bootstrap", "step_id": "plesk-key-rotation"})
    assert redacted["id"] == "plesk-access-bootstrap"
    assert redacted["step_id"] == "plesk-key-rotation"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("plesk-access-bootstrap", True),
        ("ops-plesk_key_rotation", True),
        ("rotate the plesk key", False),
        ("./scenario.json", False),
        ("https://example.test/t.json", False),
        ("nested/path-id", False),
    ],
)
def test_registry_id_detection(value: str, expected: bool) -> None:
    assert runner._looks_like_registry_id(value) is expected


def test_unknown_registry_id_fails_closed(monkeypatch) -> None:
    monkeypatch.setattr("cotutorial.portal_sync.get_user_registry_tutorial", lambda *_a, **_k: None)

    def _boom(*_args, **_kwargs):
        raise AssertionError("an unknown slug id must not be generated")

    monkeypatch.setattr(runner, "generate_tutorial", _boom)
    with pytest.raises(runner.TutorialNotFoundError) as excinfo:
        runner.plan_tutorial("plesk-access-bootstrap")
    assert "plesk-access-bootstrap" in str(excinfo.value)


def test_natural_language_still_generates(monkeypatch) -> None:
    monkeypatch.setattr("cotutorial.portal_sync.get_user_registry_tutorial", lambda *_a, **_k: None)

    def _generated(target, template_id=None, use_llm=False):
        raise RuntimeError("generated")

    monkeypatch.setattr(runner, "generate_tutorial", _generated)
    with pytest.raises(RuntimeError, match="generated"):
        runner.plan_tutorial("rotate the plesk key for me")


def test_cli_reports_unknown_id_with_exit_two(monkeypatch, capsys) -> None:
    def _raise(_target, **_kwargs):
        raise runner.TutorialNotFoundError("No tutorial named 'nope-id'")

    monkeypatch.setattr(cli, "plan_tutorial", _raise)
    monkeypatch.setattr(cli, "run_tutorial", _raise)
    code = cli.main(["verify", "nope-id"])
    assert code == 2
    assert "No tutorial named 'nope-id'" in capsys.readouterr().err


def test_bang_commands_keep_their_program_names() -> None:
    redacted = _redact_obj(
        {"bang_commands": ["plesk-key-verify", "MODE=api rotate-plesk-key", "oqllm shares list"]}
    )
    assert redacted["bang_commands"][0].startswith("plesk-key-verify")
    assert redacted["bang_commands"][1].startswith("MODE=api rotate-plesk-key")
    assert redacted["bang_commands"][2].startswith("oqllm")


def test_bang_commands_still_redact_arguments() -> None:
    key = "sk-proj-" + "ABCDEFGHIJKLMNOPQRSTUV1234567890"
    redacted = _redact_obj({"bang_commands": [f"curl -H 'X-API-Key: {key}' https://example.test"]})
    assert redacted["bang_commands"][0].startswith("curl")
    assert key not in redacted["bang_commands"][0]


def test_redact_secrets_preserves_plesk_urls_and_slugs() -> None:
    url = "https://user.cotutorial.com/?tab=plan&run=run_audit-plesk-fs-ulimit-20261213_8b746ff8&reuse=1#plan"
    assert redact_secrets(url) == url
    assert redact_secrets("plesk-keygen-api-vault --domain example.com") == "plesk-keygen-api-vault --domain example.com"
    real_key = "sk-" + "proj1234567890abcdef"
    assert redact_secrets(f"OPENAI_API_KEY={real_key}") == "OPENAI_API_KEY=[REDACTED:API_KEY]"
    assert redact_secrets(f"Bearer {real_key}") == "Bearer [REDACTED:API_KEY]"
