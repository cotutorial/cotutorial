"""Tests for TellMesh decision deep links, per-actor HiL timeline, and fail-closed deploy execution."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path

import pytest

from cotutorial.auth import build_tellmesh_permission_url
from cotutorial.hil_runtime import (
    HIL_TIMELINE_SCHEMA,
    build_tellmesh_decision_url,
    create_tellmesh_decision_request,
    execute_approved_hil_decision,
    extract_hil_actor_timeline,
    resolve_hil_status_stage,
)
from cotutorial.models import Tutorial
from cotutorial.uribus_runtime import execute_tutorial_uribus


def _signed_receipt(
    *,
    principal: str = "agent:antigravity",
    approved_by: str = "pa:308a75",
    secret: str = "test-secret",
) -> str:
    payload = {
        "schema": "tellmesh.grant-receipt/v1",
        "receipt_id": "rcpt_tm_0123456789abcdef",
        "principal": principal,
        "approved_by": approved_by,
        "uri_pattern": "proc://cotutorial/*",
        "effects": ["exec"],
        "expires_at": 2_000_000_000,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"tmrcpt1.{b64}.{sig}"


def test_tellmesh_decision_url_and_request_creation() -> None:
    legacy = build_tellmesh_permission_url("proc://device/n1/twinerd/*", effect="exec", reason="test")
    assert "pregrant_uri=" in legacy
    deep = build_tellmesh_permission_url(
        "proc://cotutorial/step/1/s1",
        request_id="dec_0123456789abcdef",
        mode="approve_and_execute",
    )
    assert deep == "https://tellmesh.com/login/permissions.html?request=dec_0123456789abcdef&mode=approve_and_execute"
    assert build_tellmesh_decision_url("dec_0123456789abcdef") == deep

    with pytest.raises(ValueError, match="Invalid TellMesh decision request_id"):
        build_tellmesh_decision_url("bad_id")

    seen = {}

    def fake_post(url: str, body: dict, headers: dict) -> dict:
        seen["url"] = url
        seen["body"] = body
        seen["headers"] = headers
        return {"ok": True, "item": {"request_id": "dec_abcdef0123456789"}}

    res = create_tellmesh_decision_request(
        uri="proc://cotutorial/step/run1/step-8",
        effect="exec",
        plan_hash="a" * 64,
        command_payload_sha256="b" * 64,
        run_id="run1",
        step_id="step-8",
        summary="Restart Heyasa services",
        bearer_token="tok-123",
        http_post=fake_post,
    )
    assert res["ok"] is True
    assert res["request_id"] == "dec_abcdef0123456789"
    assert res["decision_url"] == "https://tellmesh.com/login/permissions.html?request=dec_abcdef0123456789&mode=approve_and_execute"
    assert seen["headers"]["Authorization"] == "Bearer tok-123"
    assert seen["body"]["payload"] == {"run_id": "run1", "step_id": "step-8"}


def test_execute_approved_hil_decision_full_actor_chain_and_failures() -> None:
    secret = "test-secret"
    plan_hash = "c" * 64
    receipt = _signed_receipt(secret=secret)
    ran = []

    def fake_run(argv: list[str]) -> tuple[int, str, str]:
        ran.append(argv)
        return 0, "ok", ""

    decision = {
        "request_id": "dec_0123456789abcdef",
        "receipt_id": "rcpt_tm_0123456789abcdef",
        "status": "approved",
        "plan_hash": plan_hash,
        "decided_by": "pa:308a75",
        "approval_receipt": receipt,
    }
    out = execute_approved_hil_decision(
        run_id="run_demo",
        step_id="step-8",
        uri="proc://cotutorial/step/run_demo/step-8",
        commands=["systemctl --user restart heyasa.service"],
        expected_plan_hash=plan_hash,
        decision_item=decision,
        await_event_id="evt-await-1",
        requested_by="agent:antigravity",
        verify_command="systemctl --user is-active heyasa.service",
        native_urtlog=True,
        run_cmd=fake_run,
        hmac_secret=secret,
    )
    assert out["ok"] is True
    assert out["deployed"] is True
    assert out["verified"] is True
    assert len(ran) == 2
    tl = out["hil_timeline"]
    assert tl["schema"] == HIL_TIMELINE_SCHEMA
    assert tl["actors_observed"] == ["human:pa:308a75", "executor:cotutorial-shell", "verifier:cotutorial-probe"]
    assert [ev["status"] for ev in tl["events"]] == ["approved", "started", "deployed", "succeeded"]
    assert out["events"][2]["status"] == "deployed"
    assert out["events"][2]["custody"]["delegation_chain"] == ["agent:antigravity", "human:pa:308a75"]

    # Compat fallback keeps old urtlog wire validity while storing exact hil_status/hil_stage in metadata.
    assert resolve_hil_status_stage("awaiting_human", native_urtlog=False) == ("unknown", "in_flight")
    compat_out = execute_approved_hil_decision(
        run_id="run_demo_compat",
        step_id="step-8",
        uri="proc://cotutorial/step/run_demo/step-8",
        commands=["echo ok"],
        expected_plan_hash=plan_hash,
        decision_item=decision,
        native_urtlog=False,
        run_cmd=fake_run,
        hmac_secret=secret,
    )
    assert compat_out["events"][2]["status"] == "succeeded"
    assert compat_out["hil_timeline"]["deployed"] is True

    # Fail closed on plan_hash mismatch, self-approval, and non-zero command exit.
    bad_hash = execute_approved_hil_decision(
        run_id="r", step_id="s", uri="proc://cotutorial/step/r/s",
        commands=["echo ok"], expected_plan_hash="d" * 64, decision_item=decision, hmac_secret=secret,
    )
    assert bad_hash["ok"] is False and bad_hash["deployed"] is False

    self_app = execute_approved_hil_decision(
        run_id="r", step_id="s", uri="proc://cotutorial/step/r/s",
        commands=["echo ok"], expected_plan_hash=plan_hash,
        decision_item={**decision, "decided_by": "agent:antigravity"},
        requested_by="agent:antigravity",
        hmac_secret=secret,
    )
    assert self_app["ok"] is False and "Self-approval" in self_app["error"]

    failed_cmd = execute_approved_hil_decision(
        run_id="r", step_id="s", uri="proc://cotutorial/step/r/s",
        commands=["false"], expected_plan_hash=plan_hash,
        decision_item=decision,
        native_urtlog=True,
        run_cmd=lambda _argv: (1, "", "boom"),
        hmac_secret=secret,
    )
    assert failed_cmd["ok"] is False and failed_cmd["deployed"] is False
    assert extract_hil_actor_timeline(failed_cmd["events"], run_id="r")["deployed"] is False


def test_execute_tutorial_uribus_emits_hil_timeline(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = Tutorial.from_dict(
        {
            "schema": "cotutorial.tutorial/v1",
            "id": "hil-timeline-demo",
            "title": "HiL timeline demo",
            "steps": [
                {"id": "gate-1", "title": "Owner gate", "actor": "human", "kind": "manual", "description": "Approve deploy"},
                {"id": "deploy-1", "title": "Deploy", "actor": "machine", "kind": "write", "depends_on": ["gate-1"], "actions": [{"cmd": "echo ok"}]},
            ],
        }
    )
    _t, run1, sum1 = execute_tutorial_uribus(
        tut,
        uribus_path=tmp_path / "trace.uribus.jsonl",
    )
    assert run1.overall_status == "awaiting_human"
    assert sum1["hil_timeline"]["awaiting_human"] is True
    assert sum1["hil_timeline"]["deployed"] is False
    assert "service:cotutorial" in sum1["hil_timeline"]["actors_observed"]

    _t2, run2, sum2 = execute_tutorial_uribus(
        None,
        resume_run_id=run1.run_id,
        mark_human_done=True,
        yes=True,
        allowed_commands=("deploy-1=echo ok",),
        uribus_path=tmp_path / "trace.uribus.jsonl",
    )
    assert run2.overall_status == "completed"
    tl2 = sum2["hil_timeline"]
    assert tl2["deployed"] is True
    assert tl2["awaiting_human"] is False
    assert "human:operator" in tl2["actors_observed"]
    assert "executor:cotutorial-shell" in tl2["actors_observed"]
