"""Plesk connector URI dispatch through urirun and gate acceptance."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cotutorial.models import Tutorial, TutorialStep
from cotutorial.ops_bridge import dispatch_ecosystem_uri
from cotutorial.uribus_runtime import dispatch_uri_action
from cotutorial.urirun_gate import evaluate_urirun_acceptance

URI = "plesk://panel.example.com/site/command/sync"
PAYLOAD = {"domain": "example.com", "source_dir": "www", "apply": False}


def test_dry_run_plans_without_calling_urirun(monkeypatch):
    monkeypatch.setattr("cotutorial.ops_bridge.shutil.which", lambda _: pytest.fail("dry-run must not resolve urirun"))
    monkeypatch.setattr("cotutorial.ops_bridge.subprocess.run", lambda *a, **k: pytest.fail("dry-run must not execute"))
    result = dispatch_uri_action({"uri": URI, "payload": PAYLOAD})
    assert result["status"] == "planned"
    assert result["result"]["executor"] == "urirun"
    assert result["result"]["execute"] is False


def test_yes_dispatches_to_urirun_connector_and_redacts(monkeypatch):
    seen: list[list[str]] = []

    def fake_run(argv, **kwargs):
        seen.append(list(argv))
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"ok": True, "result": {"domain": "example.com", "note": "sk-abcdefghij123456"}}),
            stderr="",
        )

    monkeypatch.setattr("cotutorial.ops_bridge.shutil.which", lambda _: "/usr/local/bin/urirun")
    monkeypatch.setattr("cotutorial.ops_bridge.subprocess.run", fake_run)
    result = dispatch_ecosystem_uri(URI, PAYLOAD, yes=True)
    assert result is not None and result["status"] == "passed"
    argv = seen[0]
    assert argv[:4] == ["/usr/local/bin/urirun", "run", URI, "--payload"]
    assert json.loads(argv[4]) == PAYLOAD
    assert argv[5:] == ["--entry-points", "--execute", "--confirm"]
    assert "sk-abcdefghij123456" not in json.dumps(result, ensure_ascii=False)


def test_credential_fields_are_rejected_before_subprocess(monkeypatch):
    monkeypatch.setattr("cotutorial.ops_bridge.subprocess.run", lambda *a, **k: pytest.fail("secret payload must not run"))
    result = dispatch_ecosystem_uri(URI, {"domain": "example.com", "password": "nope"}, yes=True)
    assert result is not None and result["status"] == "failed"
    assert "credential field" in result["message"]


def test_nonzero_or_explicit_ok_false_fails(monkeypatch):
    monkeypatch.setattr("cotutorial.ops_bridge.shutil.which", lambda _: "/usr/local/bin/urirun")
    monkeypatch.setattr(
        "cotutorial.ops_bridge.subprocess.run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps({"ok": False, "error": "denied"}), stderr=""),
    )
    result = dispatch_ecosystem_uri(URI, PAYLOAD, yes=True)
    assert result is not None and result["status"] == "failed"


def test_urirun_gate_accepts_plesk_connector_uri():
    tut = Tutorial(
        id="plesk-docroot",
        title="Read Plesk docroot",
        summary="Read-only Plesk connector observation",
        steps=[
            TutorialStep(
                id="docroot",
                title="Observe docroot",
                actor="machine",
                kind="read",
                description="Read docroot via connector",
                actions=[{"uri": "plesk://panel.example.com/site/query/docroot", "payload": {"domain": "example.com"}}],
            )
        ],
    )
    gate = evaluate_urirun_acceptance(tut)
    assert gate["accepted"] is True
    assert gate["flow"]["steps"][0]["uri"] == "plesk://panel.example.com/site/query/docroot"
