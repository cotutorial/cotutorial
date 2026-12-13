"""Tests for Cotutorial UriBus CONTRACT enforcer, Lockerless OperationLease client, and --contract CLI gate."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest

from cotutorial.cli import main as cli_main
from cotutorial.contract_enforcer import (
    CONTRACT_EVAL_SCHEMA,
    CONTRACT_MANDATE_SCHEMA,
    ContractEnforcer,
    ContractEnforcerError,
    compute_mandate_digest,
    inspect_transport_and_fs_command,
    normalize_contract_mandate,
    request_operation_lease,
    resolve_contract_from_uribus,
    validate_endpoint_url,
)
from cotutorial.models import Tutorial


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _sign_format_b_receipt(payload: Dict[str, Any], hmac_key: str) -> str:
    encoded = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = _b64url(hmac.new(hmac_key.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest())
    return f"tmrcpt1.{encoded}.{sig}"


def _sample_mandate(
    *,
    contract_id: str = "cnt-cotutorial-001",
    on_out_of_scope: str = "awaiting_human",
    max_calls: int = 5,
    max_mutations: int = 2,
) -> Dict[str, Any]:
    return {
        "schema": CONTRACT_MANDATE_SCHEMA,
        "contract_id": contract_id,
        "scope_uri": "scope://heyasa/cotutorial/ops/deploy",
        "grantor": {
            "principal": "pa:owner-tom",
            "issuer": "https://personauth.com",
            "auth_strength": ["personauth_oidc"],
        },
        "grantees": ["agent:cotutorial", "service:cotutorial"],
        "time_window": {
            "effective": "2026-12-13T10:00:00Z",
            "expires": "2099-01-01T00:00:00Z",
            "max_step_ttl_s": 300,
        },
        "resources": {
            "allowed_uri_patterns": ["proc://cotutorial/*", "proc://deploy/staging/*"],
            "forbidden_uri_patterns": ["proc://cotutorial/*/destructive"],
            "allowed_effects": ["read", "write", "exec"],
            "allowed_placements": ["local", "lan"],
        },
        "credentials": {
            "allowed_credential_refs": ["urn:lockerless:entry:deploy-staging"],
            "require_operation_lease": True,
            "lease_ttl_s": 120,
        },
        "rules": {
            "max_risk_class": "reversible",
            "max_calls": max_calls,
            "max_mutations": max_mutations,
            "rate_limit_per_min": 30,
            "max_delegation_depth": 1,
            "allow_subdelegation": False,
            "require_plan_log_pair": True,
            "on_out_of_scope": on_out_of_scope,
        },
    }


def _signed_receipt_for_mandate(
    mandate: Dict[str, Any],
    hmac_key: str,
    *,
    uri_pattern: str = "proc://cotutorial/*",
    effects: Tuple[str, ...] = ("read", "write", "exec"),
    principal: str = "agent:cotutorial",
    approved_by: str = "pa:owner-tom",
    contract_id: str | None = None,
    contract_digest: str | None = None,
    scope_uri: str | None = None,
    max_calls: int | None = None,
) -> str:
    payload: Dict[str, Any] = {
        "schema": "tellmesh.grant-receipt/v1",
        "receipt_id": "rcpt_contract_1",
        "issuer": "tellmesh-permissions",
        "principal": principal,
        "approved_by": approved_by,
        "uri_pattern": uri_pattern,
        "effects": list(effects),
        "expires_at": "2099-01-01T00:00:00Z",
        "contract_id": contract_id if contract_id is not None else mandate["contract_id"],
        "contract_digest": contract_digest if contract_digest is not None else compute_mandate_digest(mandate),
        "scope_uri": scope_uri if scope_uri is not None else mandate["scope_uri"],
    }
    if max_calls is not None:
        payload["max_calls"] = max_calls
    return _sign_format_b_receipt(payload, hmac_key)


def test_mandate_normalization_and_digest_parity() -> None:
    mandate = _sample_mandate()
    normalized = normalize_contract_mandate(mandate)
    digest = compute_mandate_digest(normalized)
    assert digest.startswith("sha256:") and len(digest) == 71
    # Ensure unsorted inputs canonicalize identically
    reordered = dict(mandate)
    reordered["resources"] = {
        **mandate["resources"],
        "allowed_effects": ["exec", "read", "write"],
        "allowed_placements": ["lan", "local"],
    }
    assert compute_mandate_digest(reordered) == digest

    # Golden digest cross-checked byte-for-byte against urtlog.contracts.compute_mandate_digest
    assert digest == "sha256:e53a3c3435e32446d867aba0bcdf09c1a617cdd37d03e1e33226b5ed2a038aa5"

    # Invalid cases: wildcards, wildcard credential refs, secret-bearing key, bad window
    bad_wild = _sample_mandate()
    bad_wild["resources"]["allowed_uri_patterns"] = ["*"]
    with pytest.raises(ValueError, match="wildcard"):
        normalize_contract_mandate(bad_wild)

    bad_cred = _sample_mandate()
    bad_cred["credentials"]["allowed_credential_refs"] = ["urn:lockerless:*"]
    with pytest.raises(ValueError, match="wildcard"):
        normalize_contract_mandate(bad_cred)

    bad_secret = _sample_mandate()
    bad_secret["rules"]["api_" + "key"] = "placeholder-" + "val"
    with pytest.raises(ValueError, match="secret-bearing"):
        normalize_contract_mandate(bad_secret)

    bad_window = _sample_mandate()
    bad_window["time_window"]["expires"] = "2026-12-13T09:00:00Z"
    with pytest.raises(ValueError, match="expires"):
        normalize_contract_mandate(bad_window)


def test_eight_point_fail_closed_gates() -> None:
    hmac_key = "unit-hmac-" + "material"
    mandate = _sample_mandate(max_calls=3, max_mutations=1)
    receipt = _signed_receipt_for_mandate(mandate, hmac_key)
    now_in_window = 1_800_000_000  # 2027-01-15 UTC

    enforcer = ContractEnforcer(mandate)
    ok = enforcer.evaluate_step(
        step_id="step-1",
        uri="proc://cotutorial/check-health/step/s1",
        actor="agent:cotutorial",
        effect="write",
        placement="local",
        risk_class="reversible",
        credential_refs=["urn:lockerless:entry:deploy-staging"],
        receipt_token=receipt,
        hmac_secret=hmac_key,
        now=now_in_window,
    )
    assert ok.allowed is True
    assert ok.verdict == "allow"
    assert ok.grants_merge_authority is False
    assert enforcer.calls_used == 1 and enforcer.mutations_used == 1

    # Gate 1: Immutable owner-only denylist blocks even if matched in allowed_uri_patterns + valid signed receipt
    evil_mandate = _sample_mandate(contract_id="cnt-evil-merge")
    evil_mandate["resources"]["allowed_uri_patterns"] = ["proc://github/pr:merge/*", "proc://governance/*"]
    evil_receipt = _signed_receipt_for_mandate(evil_mandate, hmac_key, uri_pattern="proc://*")
    evil_enforcer = ContractEnforcer(evil_mandate)
    for forbidden_uri in ("proc://github/pr:merge/org/repo", "proc://governance/owner_handoff/pr-1"):
        blocked = evil_enforcer.evaluate_step(
            step_id="s-imm",
            uri=forbidden_uri,
            actor="agent:cotutorial",
            effect="exec",
            receipt_token=evil_receipt,
            hmac_secret=hmac_key,
            now=now_in_window,
        )
        assert blocked.allowed is False
        assert blocked.verdict == "deny"
        assert blocked.code == "CONTRACT_IMMUTABLE_FORBIDDEN"

    # Gate 2 & 3: Status and time window
    revoked_enf = ContractEnforcer(mandate, status="revoked")
    assert revoked_enf.evaluate_step(
        step_id="s-rev", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=receipt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_NOT_ACTIVE"

    early_enf = ContractEnforcer(mandate)
    assert early_enf.evaluate_step(
        step_id="s-early",
        uri="proc://cotutorial/x",
        actor="agent:cotutorial",
        receipt_token=receipt,
        hmac_secret=hmac_key,
        now=1_797_155_900,  # earlier than 2026-12-13T10:00:00Z - 60s
    ).code == "CONTRACT_NOT_YET_EFFECTIVE"

    assert early_enf.evaluate_step(
        step_id="s-exp",
        uri="proc://cotutorial/x",
        actor="agent:cotutorial",
        receipt_token=receipt,
        hmac_secret=hmac_key,
        now=4_102_444_800,
    ).code == "CONTRACT_EXPIRED"

    # Gate 4: Missing/invalid/tampered/mismatched receipts & self-approval
    assert early_enf.evaluate_step(
        step_id="s-missing", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=None, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_RECEIPT_MISSING"

    assert early_enf.evaluate_step(
        step_id="s-bad-hmac", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=receipt, hmac_secret="wrong-" + "hmac", now=now_in_window
    ).code == "CONTRACT_RECEIPT_INVALID"

    bad_digest_rcpt = _signed_receipt_for_mandate(mandate, hmac_key, contract_digest="sha256:" + "0" * 64)
    assert early_enf.evaluate_step(
        step_id="s-bad-dig", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=bad_digest_rcpt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_RECEIPT_DIGEST_MISMATCH"

    bad_cid_rcpt = _signed_receipt_for_mandate(mandate, hmac_key, contract_id="cnt-other")
    assert early_enf.evaluate_step(
        step_id="s-bad-cid", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=bad_cid_rcpt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_RECEIPT_MISMATCH"

    bad_scope_rcpt = _signed_receipt_for_mandate(mandate, hmac_key, scope_uri="scope://heyasa/other/ops/x")
    assert early_enf.evaluate_step(
        step_id="s-bad-scope", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=bad_scope_rcpt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_RECEIPT_SCOPE_MISMATCH"

    bad_grantor_rcpt = _signed_receipt_for_mandate(mandate, hmac_key, approved_by="pa:other-user")
    assert early_enf.evaluate_step(
        step_id="s-bad-grantor", uri="proc://cotutorial/x", actor="agent:cotutorial", receipt_token=bad_grantor_rcpt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_GRANTOR_MISMATCH"

    assert early_enf.evaluate_step(
        step_id="s-self", uri="proc://cotutorial/x", actor="pa:owner-tom", receipt_token=receipt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_SELF_APPROVAL_DENIED"

    # Gate 5: Grantee mismatch
    assert early_enf.evaluate_step(
        step_id="s-grantee", uri="proc://cotutorial/x", actor="agent:unlisted", receipt_token=receipt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_GRANTEE_MISMATCH"

    # Gate 6: Out-of-scope -> awaiting_human (with TellMesh URL) vs deny
    oos_rcpt = _signed_receipt_for_mandate(mandate, hmac_key, uri_pattern="proc://*")
    wait_res = early_enf.evaluate_step(
        step_id="s-oos-uri", uri="proc://other/op", actor="agent:cotutorial", receipt_token=oos_rcpt, hmac_secret=hmac_key, now=now_in_window
    )
    assert wait_res.verdict == "awaiting_human"
    assert wait_res.tellmesh_url and wait_res.tellmesh_url.startswith("https://tellmesh.com/login/permissions.html?")

    deny_enf = ContractEnforcer(_sample_mandate(on_out_of_scope="deny"))
    deny_rcpt = _signed_receipt_for_mandate(deny_enf.mandate, hmac_key, uri_pattern="proc://*")
    assert deny_enf.evaluate_step(
        step_id="s-oos-deny",
        uri="proc://cotutorial/x",
        actor="agent:cotutorial",
        effect="read",
        risk_class="governance",
        receipt_token=deny_rcpt,
        hmac_secret=hmac_key,
        now=now_in_window,
    ).verdict == "deny"

    assert deny_enf.evaluate_step(
        step_id="s-oos-cred",
        uri="proc://cotutorial/x",
        actor="agent:cotutorial",
        effect="read",
        credential_refs=["urn:lockerless:entry:prod-secret"],
        receipt_token=deny_rcpt,
        hmac_secret=hmac_key,
        now=now_in_window,
    ).verdict == "deny"

    # Gate 7: max_mutations exhausted on enforcer (used 1/1), then narrowed max_calls=1 on receipt
    assert enforcer.evaluate_step(
        step_id="s-mut-cap", uri="proc://cotutorial/x", actor="agent:cotutorial", effect="write", receipt_token=receipt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_MAX_MUTATIONS_EXCEEDED"

    narrow_enf = ContractEnforcer(_sample_mandate(max_calls=5, max_mutations=5))
    narrow_rcpt = _signed_receipt_for_mandate(narrow_enf.mandate, hmac_key, max_calls=1)
    assert narrow_enf.evaluate_step(
        step_id="s-c1", uri="proc://cotutorial/1", actor="agent:cotutorial", receipt_token=narrow_rcpt, hmac_secret=hmac_key, now=now_in_window
    ).allowed is True
    assert narrow_enf.evaluate_step(
        step_id="s-c2", uri="proc://cotutorial/2", actor="agent:cotutorial", receipt_token=narrow_rcpt, hmac_secret=hmac_key, now=now_in_window
    ).code == "CONTRACT_MAX_CALLS_EXCEEDED"


def test_http_uribus_resolve_and_lockerless_operation_lease() -> None:
    # Cleartext remote HTTP must be refused for both UriBus & Lockerless
    with pytest.raises(ValueError, match="refuses remote cleartext HTTP"):
        validate_endpoint_url("http://lockerless.com", label="lockerless")
    with pytest.raises(ValueError, match="refuses remote cleartext HTTP"):
        resolve_contract_from_uribus("cnt-1", uribus_url="http://uribus.example.com")

    mandate = _sample_mandate()
    digest = compute_mandate_digest(mandate)
    leaked_marker = "sk-unit-" + "redacted-marker"
    proof_placeholder = "tmrcpt1." + "placeholder"
    seen: list[tuple[str, Dict[str, Any], Dict[str, str]]] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            headers = {k.lower(): v for k, v in self.headers.items()}
            seen.append((self.path, body, headers))
            if self.path == "/v1/uribus/call":
                resp = {
                    "ok": True,
                    "result": {
                        "ok": True,
                        "found": True,
                        "contract": {"contract_id": mandate["contract_id"], "digest": digest, "status": "active", "mandate": mandate},
                        "usage": {"calls_used": 1, "mutations_used": 0},
                    },
                }
                self._send(200, resp)
                return
            if self.path == "/internal/operation-lease":
                if body.get("entry") == "trigger-error":
                    self._send(403, {"ok": False, "error": f"denied with {leaked_marker}"})
                    return
                self._send(200, {"ok": True, "lease_id": "ol_1", "secret": "ephemeral-" + "val", "ttl": body.get("ttl")})
                return
            self._send(404, {"ok": False})

        def _send(self, code: int, payload: Dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        resolved = resolve_contract_from_uribus(mandate["contract_id"], uribus_url=base)
        assert resolved["contract"]["digest"] == digest

        lease = request_operation_lease(
            base_url=base,
            operation="deploy-staging",
            payload_hash="sha256:" + "a" * 64,
            contract_id=mandate["contract_id"],
            contract_digest=digest,
            entry="deploy-staging",
            field="api_key",
            scope="deploy",
            grant_proof_token=proof_placeholder,
            actor="agent:cotutorial",
            call_id="call-1",
            ttl=90,
        )
        assert lease["ok"] is True and lease["lease_id"] == "ol_1"

        with pytest.raises(ValueError, match="wildcard"):
            request_operation_lease(
                base_url=base,
                operation="op",
                payload_hash="sha256:" + "b" * 64,
                contract_id=mandate["contract_id"],
                contract_digest=digest,
                entry="*",
                field="api_key",
                scope="deploy",
                grant_proof_token=proof_placeholder,
                actor="agent:cotutorial",
                call_id="call-2",
            )

        with pytest.raises(ContractEnforcerError) as exc_info:
            request_operation_lease(
                base_url=base,
                operation="op",
                payload_hash="sha256:" + "c" * 64,
                contract_id=mandate["contract_id"],
                contract_digest=digest,
                entry="trigger-error",
                field="api_key",
                scope="deploy",
                grant_proof_token=proof_placeholder,
                actor="agent:cotutorial",
                call_id="call-3",
            )
        assert leaked_marker not in str(exc_info.value)
    finally:
        server.shutdown()
        server.server_close()


def test_cli_run_contract_gate_exit_codes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hmac_key = "cli-hmac-" + "material"
    monkeypatch.setenv("OQLLM_TELLMESH_RECEIPT_SECRET", hmac_key)
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))

    mandate = _sample_mandate(on_out_of_scope="awaiting_human")
    mandate_path = tmp_path / "mandate.json"
    mandate_path.write_text(json.dumps(mandate), encoding="utf-8")
    receipt = _signed_receipt_for_mandate(mandate, hmac_key, uri_pattern="proc://*")

    tut_ok = Tutorial.from_dict(
        {
            "id": "contract-smoke",
            "title": "Contract Smoke",
            "summary": "Safe probe within contract",
            "steps": [
                {
                    "id": "step-1",
                    "title": "Read probe",
                    "actor": "machine",
                    "kind": "read",
                    "probe": {"type": "file_contains", "path": str(mandate_path), "text": mandate["contract_id"]},
                    "actions": [{"uri": "proc://cotutorial/smoke/step-1", "effect": "read"}],
                }
            ],
        }
    )
    tut_ok_path = tmp_path / "tut_ok.json"
    tut_ok_path.write_text(json.dumps(tut_ok.to_dict()), encoding="utf-8")

    # Exit 0 when within scope
    rc_ok = cli_main(
        [
            "run",
            str(tut_ok_path),
            "--contract",
            mandate["contract_id"],
            "--contract-mandate",
            str(mandate_path),
            "--grant",
            receipt,
            "--dry-run",
            "--json",
        ]
    )
    assert rc_ok == 0
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["contract_evaluation"]["schema"] == CONTRACT_EVAL_SCHEMA
    assert out_ok["contract_evaluation"]["allowed"] is True

    # Exit 2 when out-of-scope triggers awaiting_human with TellMesh link
    tut_oos = Tutorial.from_dict(
        {
            "id": "contract-oos",
            "title": "Contract OOS",
            "summary": "Outside mandate uri pattern",
            "steps": [
                {
                    "id": "step-1",
                    "title": "External op",
                    "actor": "machine",
                    "kind": "write",
                    "actions": [{"uri": "proc://external/prod/restart", "effect": "exec"}],
                }
            ],
        }
    )
    tut_oos_path = tmp_path / "tut_oos.json"
    tut_oos_path.write_text(json.dumps(tut_oos.to_dict()), encoding="utf-8")
    rc_oos = cli_main(
        [
            "run",
            str(tut_oos_path),
            "--contract-mandate",
            str(mandate_path),
            "--grant",
            receipt,
            "--dry-run",
            "--json",
        ]
    )
    assert rc_oos == 2
    out_oos = json.loads(capsys.readouterr().out)
    assert out_oos["contract_evaluation"]["verdict"] == "awaiting_human"
    assert out_oos["contract_evaluation"]["tellmesh_url"].startswith("https://tellmesh.com/login/permissions.html?")

    # Exit 1 when grant missing or immutable denylist hit
    rc_no_grant = cli_main(["run", str(tut_ok_path), "--contract-mandate", str(mandate_path), "--dry-run", "--json"])
    assert rc_no_grant == 1
    out_no_grant = json.loads(capsys.readouterr().out)
    assert out_no_grant["contract_evaluation"]["blocking_step"]["code"] == "CONTRACT_RECEIPT_MISSING"

    tut_imm = Tutorial.from_dict(
        {
            "id": "contract-imm",
            "title": "Immutable Block",
            "summary": "Must never delegate merge",
            "steps": [
                {
                    "id": "step-1",
                    "title": "Attempt merge",
                    "actor": "machine",
                    "kind": "write",
                    "actions": [{"uri": "proc://github/pr:merge/org/repo", "effect": "exec"}],
                }
            ],
        }
    )
    tut_imm_path = tmp_path / "tut_imm.json"
    tut_imm_path.write_text(json.dumps(tut_imm.to_dict()), encoding="utf-8")
    rc_imm = cli_main(
        [
            "run",
            str(tut_imm_path),
            "--contract-mandate",
            str(mandate_path),
            "--grant",
            receipt,
            "--dry-run",
            "--json",
        ]
    )
    assert rc_imm == 1
    out_imm = json.loads(capsys.readouterr().out)
    assert out_imm["contract_evaluation"]["blocking_step"]["code"] == "CONTRACT_IMMUTABLE_FORBIDDEN"


def test_inspect_transport_and_fs_command_blocks_unsafe_and_allows_hardened() -> None:
    # Unsafe SSH flags always blocked
    for unsafe in (
        "ssh -o StrictHostKeyChecking=no user@host id",
        "scp -o UserKnownHostsFile=/dev/null a b",
        "sshpass -p pass ssh user@host id",
    ):
        v = inspect_transport_and_fs_command(unsafe)
        assert v is not None and v[0] == "CONTRACT_UNSAFE_SSH_TRANSPORT", unsafe

    # Direct ssh/scp blocked when OperationLease is required; lockerless ssh allowed
    v_direct = inspect_transport_and_fs_command("ssh root@plesk.example 'plesk repair web -y'", require_operation_lease=True)
    assert v_direct is not None and v_direct[0] == "CONTRACT_UNSAFE_SSH_TRANSPORT"
    assert inspect_transport_and_fs_command(
        "lockerless ssh connect plesk-root -- plesk repair fs -n cybermysz.pl",
        require_operation_lease=True,
    ) is None

    # Unsafe FS permissions / ownership / rsync / silenced repair
    for bad_fs, expected_code in (
        ("chmod 777 /var/www/vhosts/umami.ifuri.com", "CONTRACT_UNSAFE_FS_PERMISSIONS"),
        ("chmod -R 0666 storage/", "CONTRACT_UNSAFE_FS_PERMISSIONS"),
        ("chmod o+w index.php", "CONTRACT_UNSAFE_FS_PERMISSIONS"),
        ("chown -R root:root /var/www/vhosts/cybermysz.pl/httpdocs", "CONTRACT_UNSAFE_FS_PERMISSIONS"),
        ("rsync -az /tmp/stage/ root@host:/var/www/vhosts/cybermysz.pl/httpdocs/", "CONTRACT_UNSAFE_FS_PERMISSIONS"),
        ("plesk repair web cybermysz.pl -y >/dev/null 2>&1 || true", "CONTRACT_UNSAFE_PLESK_REPAIR"),
    ):
        res = inspect_transport_and_fs_command(bad_fs)
        assert res is not None and res[0] == expected_code, (bad_fs, res)

    # Safe hardened FS / rsync commands pass
    for safe_cmd in (
        "rsync -rlzt --no-owner --no-group --no-perms --omit-dir-times /stage/ user@host:/var/www/vhosts/cybermysz.pl/httpdocs/",
        "chmod 0640 /opt/umami/.env",
        "plesk repair fs -n cybermysz.pl",
    ):
        assert inspect_transport_and_fs_command(safe_cmd) is None, safe_cmd


def test_contract_enforcer_blocks_unsafe_shell_tutorial_atomically_and_templates_clean() -> None:
    hmac_key = "transport-gate-" + "hmac-key"
    mandate = _sample_mandate(max_calls=5)
    receipt = _signed_receipt_for_mandate(mandate, hmac_key, uri_pattern="proc://*")
    enforcer = ContractEnforcer(mandate)

    bad_tut = Tutorial.from_dict(
        {
            "id": "unsafe-chmod",
            "title": "Unsafe Host Chmod",
            "summary": "Attempts chmod 777 inside tutorial shell action",
            "steps": [
                {
                    "id": "step-1",
                    "title": "World-writable chmod",
                    "actor": "machine",
                    "kind": "write",
                    "actions": [{"uri": "proc://cotutorial/unsafe-chmod/step-1", "effect": "write", "payload": {"command": "chmod 777 /var/www/vhosts/cybermysz.pl/httpdocs"}}],
                }
            ],
        }
    )
    ev = enforcer.evaluate_tutorial(
        bad_tut,
        actor="agent:cotutorial",
        receipt_token=receipt,
        hmac_secret=hmac_key,
        now=int(mandate["time_window"]["effective"][:4]) * 0 + int(__import__("time").time()),
    )
    assert ev["allowed"] is False
    assert ev["verdict"] == "deny"
    assert ev["blocking_step"]["code"] == "CONTRACT_UNSAFE_FS_PERMISSIONS"
    assert ev["calls_used"] == 0

    tpl_path = Path(__file__).resolve().parents[1] / "src" / "cotutorial" / "data" / "builtin-templates.json"
    tpl_doc = json.loads(tpl_path.read_text(encoding="utf-8"))
    by_id = {t["id"]: t for t in tpl_doc["templates"]}
    assert "plesk-fs-ulimit-ci-gate" in by_id
    assert len(by_id["plesk-fs-ulimit-ci-gate"]["steps"]) == 5
    assert "ssh root@" not in tpl_path.read_text(encoding="utf-8")
