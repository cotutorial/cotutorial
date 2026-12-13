"""Tests for unified TellMesh grant verification, --var rendering, ecosystem URIs, and UriBus receipts."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from cotutorial.auth import verify_grant_receipt
from cotutorial.cli import main as cli_main
from cotutorial.models import Tutorial
from cotutorial.ops_bridge import (
    dispatch_ecosystem_uri,
    execute_tellmesh_verified_owner_handoff,
    parse_var_entries,
    render_tutorial_vars,
)
from cotutorial.run_receipt import verify_run_receipt
from cotutorial.uribus_runtime import execute_tutorial_uribus


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _make_format_a_portal_receipt(payload: dict, secret: str) -> str:
    body = {k: v for k, v in payload.items() if k != "signature"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    full = {**body, "signature": sig}
    return "tmrcpt1." + _b64url(json.dumps(full, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _make_format_b_mint_receipt(payload: dict, secret: str) -> str:
    body = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    sig = _b64url(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"tmrcpt1.{body}.{sig}"


def test_verify_grant_receipt_format_a_and_format_b() -> None:
    hmac_key = "unit-" + "hmac-material"
    future_iso = "2099-01-01T00:00:00Z"
    portal_tok = _make_format_a_portal_receipt(
        {
            "schema": "tellmesh.grant-receipt/v1",
            "receipt_id": "rcpt_tm_1",
            "issuer": "tellmesh-permissions",
            "principal": "urn:uritime:heyasa:service:daemon",
            "approved_by": "tom@sapletta.com",
            "uri_pattern": "proc://twinerd/*",
            "effects": ["execute"],
            "expires_at": future_iso,
        },
        hmac_key,
    )
    verified_a = verify_grant_receipt(
        portal_tok,
        required_uri="proc://twinerd/prepanel/handoff",
        required_effect="exec",
        hmac_secret=hmac_key,
        require_hmac=True,
    )
    assert verified_a["receipt_id"] == "rcpt_tm_1"

    mint_tok = _make_format_b_mint_receipt(
        {
            "schema": "tellmesh.grant-receipt/v1",
            "delegation_id": "del-1",
            "uri_pattern": "proc://twinerd/*",
            "effects": ["execute"],
            "expires_at": 4070908800,
        },
        hmac_key,
    )
    verified_b = verify_grant_receipt(
        mint_tok,
        required_uri="proc://twinerd/ci/rerun",
        required_effect="exec",
        hmac_secret=hmac_key,
        require_hmac=True,
    )
    assert verified_b["delegation_id"] == "del-1"

    with pytest.raises(ValueError, match="expired"):
        verify_grant_receipt(
            _make_format_a_portal_receipt(
                {
                    "schema": "tellmesh.grant-receipt/v1",
                    "receipt_id": "rcpt_exp",
                    "issuer": "tellmesh-permissions",
                    "principal": "agent",
                    "approved_by": "owner",
                    "uri_pattern": "proc://twinerd/*",
                    "effects": ["exec"],
                    "expires_at": "2020-01-01T00:00:00Z",
                },
                hmac_key,
            ),
            hmac_secret=hmac_key,
            now=1800000000,
        )

    with pytest.raises(ValueError, match="self-approval"):
        verify_grant_receipt(
            _make_format_a_portal_receipt(
                {
                    "schema": "tellmesh.grant-receipt/v1",
                    "receipt_id": "rcpt_self",
                    "issuer": "tellmesh-permissions",
                    "principal": "same-actor",
                    "approved_by": "same-actor",
                    "uri_pattern": "proc://twinerd/*",
                    "effects": ["exec"],
                    "expires_at": future_iso,
                },
                hmac_key,
            ),
            hmac_secret=hmac_key,
        )

    with pytest.raises(ValueError, match="HMAC"):
        verify_grant_receipt(portal_tok, hmac_secret="wrong-" + "material", require_hmac=True)

    with pytest.raises(ValueError, match="required"):
        verify_grant_receipt(portal_tok, hmac_secret="", require_hmac=True)


def test_render_tutorial_vars_and_unresolved_rejection() -> None:
    tut = Tutorial.from_dict(
        {
            "id": "policy-cascade-{{repo}}",
            "title": "Check {{repo}} PR {{pr}}",
            "steps": [
                {
                    "id": "step-1",
                    "title": "Inspect {{repo}}",
                    "actor": "machine",
                    "kind": "read",
                    "probe": {"type": "git_ref", "ref": "{{branch}}"},
                }
            ],
        }
    )
    vars_map = parse_var_entries(["repo=twinerd/prepanel", "pr=38", "branch=HEAD"])
    rendered = render_tutorial_vars(tut, vars_map)
    assert rendered.id == "policy-cascade-twinerd/prepanel"
    assert rendered.steps[0].probe == {"type": "git_ref", "ref": "HEAD"}
    assert rendered.plan_hash != tut.plan_hash

    with pytest.raises(ValueError, match="Unresolved tutorial template variable"):
        render_tutorial_vars(tut, {"repo": "twinerd/prepanel"})


def test_dispatch_ecosystem_uri_handlers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sample_tok = "unit-access-" + "placeholder"
    sample_gh = "ghp_" + "A1B2C3D4E5F6G7H8I9J0"
    creds_file = tmp_path / "credentials.json"
    creds_file.write_text(
        json.dumps(
            {
                "issuer": "https://personauth.com",
                "client_id": "cotutorial-cli",
                "access_token": sample_tok,
                "sub": "pa_123",
                "email": "owner@example.com",
                "principal": "pa:abc",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("cotutorial.ops_bridge.load_credentials", lambda: json.loads(creds_file.read_text()))
    pa_res = dispatch_ecosystem_uri("proc://personauth/whoami", {"offline": True})
    assert pa_res is not None
    assert pa_res["status"] == "passed"
    assert sample_tok not in json.dumps(pa_res)

    lk_plan = dispatch_ecosystem_uri(
        "proc://lockerless/exec",
        {
            "name": "gh-cli",
            "origin": "https://github.com",
            "field": "api_key",
            "env_var": "GH_TOKEN",
            "command": ["gh", "api", "user"],
        },
        dry_run=True,
        yes=False,
    )
    assert lk_plan is not None and lk_plan["status"] == "planned"

    monkeypatch.setattr(
        "cotutorial.ops_bridge.subprocess.run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=f"ok {sample_gh}", stderr=""),
    )
    lk_exec = dispatch_ecosystem_uri(
        "proc://lockerless/exec",
        {
            "name": "gh-cli",
            "origin": "https://github.com",
            "field": "api_key",
            "env_var": "GH_TOKEN",
            "command": ["gh", "api", "user"],
        },
        dry_run=False,
        yes=True,
    )
    assert lk_exec is not None and lk_exec["status"] == "passed"
    assert sample_gh not in lk_exec["result"]["stdout"]

    tm_env = tmp_path / "daemon_status.json"
    tm_env.write_text(
        json.dumps(
            {
                "timestamp": "2026-12-13T10:00:00Z",
                "willman": {"status": "reconciled"},
                "uribus_autonomy": {
                    "status": "ok",
                    "tellmesh_decisions": {"status": "pending_owner", "pending_count": 2, "approved_count": 150},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("HEYASA_DAEMON_STATUS_PATH", str(tm_env))
    hy_res = dispatch_ecosystem_uri("proc://heyasa/status", {})
    assert hy_res is not None and hy_res["result"]["tellmesh_decisions"]["pending_count"] == 2

    monkeypatch.setattr(
        "cotutorial.ops_bridge._tellmesh_api_call",
        lambda method, action, body=None: (
            True,
            200,
            {
                "counts": {"pending": 1},
                "role": "agent_client",
                "can_decide": False,
                "items": [{"request_id": "dec_1", "status": "pending", "approval_receipt": "tmrcpt1.secret"}],
            },
        ),
    )
    tm_res = dispatch_ecosystem_uri("proc://tellmesh/decisions/list", {})
    assert tm_res is not None and tm_res["status"] == "passed"
    assert "tmrcpt1.secret" not in json.dumps(tm_res)


def test_execute_tellmesh_verified_owner_handoff_security_boundaries(tmp_path: Path) -> None:
    worktree_id = "ticket-957--extend-scope-grammar"
    leases_dir = tmp_path / ".subactor" / "leases"
    leases_dir.mkdir(parents=True)
    lease_path = leases_dir / f"{worktree_id}.json"
    lease_path.write_text(
        json.dumps(
            {
                "ownerActor": "agent:antigravity",
                "ownerSession": "old-session-1",
                "leaseRevision": 1,
                "fencingToken": 1,
            }
        ),
        encoding="utf-8",
    )

    seen_calls: list[dict] = []

    class FakeOwnerHandoff:
        @staticmethod
        def observe(root: Path, wid: str) -> dict:
            return {
                "head": "a" * 40,
                "dirty": "b" * 64,
                "intent": "c" * 64,
                "scope": "d" * 64,
                "primaryCheckout": str(root),
                "repositoryRef": "twinerd/prepanel",
            }

        @staticmethod
        def handoff(root: Path, request: dict, *, apply: bool = False, authorization_fd=None, verifier=None) -> dict:
            if not apply:
                return {"status": "planned", "grantsAuthority": False}
            raw_auth = json.loads(Path("/dev/fd/" + str(authorization_fd)).read_text() if False else __import__("os").pread(authorization_fd, 65536, 0).decode())
            ev = verifier(request, raw_auth)
            seen_calls.append({"request": request, "evidence": ev})
            return {"status": "handoff", "grantsAuthority": True, "leaseRevision": 2, "fencingToken": 2}

    planned = execute_tellmesh_verified_owner_handoff(
        repo_root=tmp_path,
        worktree_id=worktree_id,
        target_actor="agent:antigravity",
        target_session="new-session-2",
        apply=False,
        owner_handoff_module=FakeOwnerHandoff,
    )
    assert planned["status"] == "planned"
    req_digest = planned["requestDigest"]
    hmac_key = "handoff-unit-" + "hmac-material"

    # Reject standing agent delegation receipt!
    agent_delegation_tok = _make_format_b_mint_receipt(
        {
            "schema": "tellmesh.grant-receipt/v1",
            "delegation_id": "del-20261212-cotutorial-ops",
            "delegated_by": "subactor-owner-delegation",
            "issuer": "tellmesh-permissions",
            "principal": "owner:tom",
            "approved_by": "owner:tom2",
            "plan_hash": req_digest,
            "uri_pattern": "proc://twinerd/*",
            "effects": ["execute"],
            "expires_at": "2099-01-01T00:00:00Z",
        },
        hmac_key,
    )
    with pytest.raises(ValueError, match="Standing agent delegation"):
        execute_tellmesh_verified_owner_handoff(
            repo_root=tmp_path,
            worktree_id=worktree_id,
            target_actor="agent:antigravity",
            target_session="new-session-2",
            apply=True,
            tellmesh_receipt=agent_delegation_tok,
            hmac_secret=hmac_key,
            owner_handoff_module=FakeOwnerHandoff,
        )

    # Reject wrong plan_hash!
    wrong_hash_tok = _make_format_a_portal_receipt(
        {
            "schema": "tellmesh.grant-receipt/v1",
            "receipt_id": "rcpt_wrong",
            "issuer": "tellmesh-permissions",
            "principal": "agent:heyasa",
            "approved_by": "owner@sapletta.com",
            "plan_hash": "0" * 64,
            "uri_pattern": "proc://governance/owner-handoff/apply",
            "effects": ["execute"],
            "expires_at": "2099-01-01T00:00:00Z",
        },
        hmac_key,
    )
    with pytest.raises(ValueError, match="plan_hash"):
        execute_tellmesh_verified_owner_handoff(
            repo_root=tmp_path,
            worktree_id=worktree_id,
            target_actor="agent:antigravity",
            target_session="new-session-2",
            apply=True,
            tellmesh_receipt=wrong_hash_tok,
            hmac_secret=hmac_key,
            owner_handoff_module=FakeOwnerHandoff,
        )

    # Accept genuine Portal owner-approved receipt bound to exact requestDigest
    good_tok = _make_format_a_portal_receipt(
        {
            "schema": "tellmesh.grant-receipt/v1",
            "receipt_id": "rcpt_tm_handoff_ok",
            "issuer": "tellmesh-permissions",
            "principal": "agent:heyasa",
            "approved_by": "owner@sapletta.com",
            "plan_hash": req_digest,
            "uri_pattern": "proc://governance/owner-handoff/apply",
            "effects": ["execute"],
            "expires_at": "2099-01-01T00:00:00Z",
        },
        hmac_key,
    )
    applied = execute_tellmesh_verified_owner_handoff(
        repo_root=tmp_path,
        worktree_id=worktree_id,
        target_actor="agent:antigravity",
        target_session="new-session-2",
        apply=True,
        tellmesh_receipt=good_tok,
        hmac_secret=hmac_key,
        owner_handoff_module=FakeOwnerHandoff,
    )
    assert applied["status"] == "passed"
    assert applied["verificationRef"] == "tellmesh:rcpt_tm_handoff_ok"
    assert len(seen_calls) == 1
    assert seen_calls[0]["evidence"]["requestDigest"] == req_digest


def test_execute_tutorial_uribus_supports_shell_probes_receipts_and_vars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    status_file = tmp_path / "daemon_status.json"
    status_file.write_text(
        json.dumps({"timestamp": "2026-12-13T10:00:00Z", "willman": {"status": "ok"}, "uribus_autonomy": {"status": "ok", "tellmesh_decisions": {}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("HEYASA_DAEMON_STATUS_PATH", str(status_file))

    tut = Tutorial.from_dict(
        {
            "id": "uribus-unified-test",
            "title": "UriBus unified {{target_name}}",
            "steps": [
                {
                    "id": "step-1-probe",
                    "title": "Shell probe",
                    "actor": "machine",
                    "kind": "read",
                    "probe": {"type": "shell", "command": "echo probe-ok-{{target_name}}", "expect": {"exit": 0}},
                },
                {
                    "id": "step-2-eco",
                    "title": "HeyAsa URI action",
                    "actor": "machine",
                    "kind": "write",
                    "depends_on": ["step-1-probe"],
                    "actions": [{"uri": "proc://heyasa/status", "payload": {}}],
                },
            ],
        }
    )
    rendered = render_tutorial_vars(tut, {"target_name": "prepanel"})
    receipt_path = tmp_path / "receipt.json"
    uribus_path = tmp_path / "trace.jsonl"
    _, run, summary = execute_tutorial_uribus(
        rendered,
        uribus_path=uribus_path,
        yes=True,
        allow_shell_probes=True,
        receipt_out=str(receipt_path),
    )
    assert run.overall_status == "completed"
    assert receipt_path.is_file()
    assert uribus_path.is_file()
    assert summary["receipt_out"] == str(receipt_path)
    verified = verify_run_receipt(receipt_path)
    assert verified["ok"] is True

    # Also test CLI path with --var + --executor uribus + --receipt-out + --allow-shell-probes
    tut_file = tmp_path / "tut.json"
    tut_file.write_text(json.dumps(tut.to_dict()), encoding="utf-8")
    rc = cli_main(
        [
            "run",
            str(tut_file),
            "--executor",
            "uribus",
            "--yes",
            "--allow-shell-probes",
            "--var",
            "target_name=cli-check",
            "--receipt-out",
            str(tmp_path / "cli-receipt.json"),
            "--uribus-log",
            str(tmp_path / "cli-trace.jsonl"),
            "--json",
        ]
    )
    assert rc == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["run"]["overall_status"] == "completed"
    assert verify_run_receipt(tmp_path / "cli-receipt.json")["ok"] is True
