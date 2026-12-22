"""Template variable rendering, ecosystem proc:// URI dispatch, and TellMesh-verified owner handoff."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from cotutorial import redact_secrets
from cotutorial.auth import (
    DEFAULT_CLIENT_ID,
    DEFAULT_ISSUER,
    lease_tellmesh_grant_hmac,
    list_lockerless_metadata,
    load_credentials,
    verify_grant_receipt,
    verify_userinfo,
)
from cotutorial.models import Tutorial

_VAR_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_PLACEHOLDER_RE = re.compile(r"\{\{([^{}]+)\}\}")
_SENSITIVE_KEY_PARTS = ("token", "secret", "receipt", "password", "api_key", "private_key")
_FORBIDDEN_ECOSYSTEM_PREFIXES = (
    "proc://personauth/",
    "proc://lockerless/",
    "proc://tellmesh/",
    "proc://heyasa/",
    "proc://governance/",
    "plesk://",
)
_PLESK_SECRET_KEY_PARTS = ("password", "passwd", "secret", "token", "api_key", "private_key", "passphrase", "totp", "otp")


def parse_var_entries(entries: Sequence[str]) -> Dict[str, str]:
    """Parse repeatable KEY=VALUE pairs into a validated mapping."""
    out: Dict[str, str] = {}
    for entry in entries:
        if "=" not in entry:
            raise ValueError(f"Invalid --var entry {entry!r}; expected KEY=VALUE")
        key, val = entry.split("=", 1)
        if not _VAR_KEY_RE.fullmatch(key):
            raise ValueError(f"Invalid --var key {key!r}")
        out[key] = val
    return out


def _replace_vars(obj: Any, variables: Mapping[str, str], unresolved: set[str]) -> Any:
    if isinstance(obj, str):
        prefix = "twinerd-action "
        if obj.startswith(prefix):
            payload_raw = obj[len(prefix):]
            try:
                payload_obj = json.loads(payload_raw)
            except ValueError:
                payload_obj = None
            if payload_obj is not None:
                rendered_payload = _replace_vars(payload_obj, variables, unresolved)
                return prefix + json.dumps(rendered_payload, ensure_ascii=False, separators=(",", ":"))

        def _sub(match: re.Match[str]) -> str:
            name = match.group(1).strip()
            if name in variables:
                return str(variables[name])
            unresolved.add(name)
            return match.group(0)

        return _PLACEHOLDER_RE.sub(_sub, obj)
    if isinstance(obj, list):
        return [_replace_vars(item, variables, unresolved) for item in obj]
    if isinstance(obj, dict):
        return {k: _replace_vars(v, variables, unresolved) for k, v in obj.items()}
    return obj


def render_tutorial_vars(
    tut: Tutorial,
    variables: Mapping[str, str],
    *,
    fail_on_unresolved: bool = True,
) -> Tutorial:
    """Render `{{key}}` placeholders recursively and recompute `plan_hash`."""
    effective_vars = dict(variables)
    if "login_url" not in effective_vars and "origin" in effective_vars:
        effective_vars["login_url"] = effective_vars["origin"]
    unresolved: set[str] = set()
    raw = tut.to_dict()
    raw.pop("plan_hash", None)
    rendered = _replace_vars(raw, effective_vars, unresolved)
    if fail_on_unresolved and unresolved:
        raise ValueError("Unresolved tutorial template variable(s): " + ", ".join(sorted(unresolved)))
    rendered.pop("plan_hash", None)
    return Tutorial.from_dict(rendered)


def _sanitize_tellmesh_obj(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: Dict[str, Any] = {}
        for k, v in obj.items():
            if any(part in str(k).lower() for part in _SENSITIVE_KEY_PARTS):
                continue
            out[k] = _sanitize_tellmesh_obj(v)
        return out
    if isinstance(obj, list):
        return [_sanitize_tellmesh_obj(item) for item in obj]
    return obj


def _resolve_tellmesh_auth() -> tuple[str, str]:
    origin = os.environ.get("TELLMESH_ORIGIN", "").strip()
    token = os.environ.get("TELLMESH_DECISION_TOKEN", "").strip()
    env_file = Path.home() / ".config" / "heyasa" / "tellmesh-decisions.env"
    if (not origin or not token) and env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k == "TELLMESH_ORIGIN" and not origin:
                origin = v
            elif k in ("TELLMESH_DECISION_TOKEN", "HEYASA_MESH_TOKEN") and not token:
                token = v
    if not token:
        try:
            proc = subprocess.run(
                [
                    "lockerless",
                    "lease",
                    "--name",
                    "tellmesh-heyasa",
                    "--origin",
                    "https://tellmesh.com",
                    "--field",
                    "api_key",
                    "--purpose",
                    "cotutorial-tellmesh-ops",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                tok = (json.loads(proc.stdout) or {}).get("secret")
                if isinstance(tok, str) and tok.strip():
                    token = tok.strip()
        except Exception:
            pass
    return (origin or "https://tellmesh.com").rstrip("/"), token


def _tellmesh_api_call(
    method: str,
    action: str,
    *,
    body: Optional[Dict[str, Any]] = None,
    timeout: float = 10.0,
) -> tuple[bool, int, Dict[str, Any]]:
    origin, token = _resolve_tellmesh_auth()
    if not token:
        return False, 401, {"ok": False, "code": "tellmesh_token_missing"}
    url = f"{origin}/login/permissions-api.php?{urllib.parse.urlencode({'action': action})}"
    headers = {
        "Accept": "application/json",
        "X-Tellmesh-Permissions": "1",
        "Authorization": f"Bearer {token}",
    }
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    if raw is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=raw, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return True, int(resp.status), data if isinstance(data, dict) else {"raw": data}
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8", errors="replace"))
        except Exception:
            err = {"error": f"http_{exc.code}"}
        return False, int(exc.code), err if isinstance(err, dict) else {"error": str(err)}
    except Exception as exc:
        return False, 503, {"ok": False, "code": "tellmesh_unreachable", "error": str(exc)}


def _handle_personauth_whoami(uri_raw: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    creds = load_credentials()
    if not creds or not creds.get("access_token"):
        return {"status": "failed", "uri": uri_raw, "message": "PersonAuth credentials not configured; run cotutorial login."}
    cached = {
        "sub": creds.get("sub"),
        "email": creds.get("email"),
        "email_verified": True if creds.get("email") else False,
        "client_id": creds.get("client_id") or DEFAULT_CLIENT_ID,
        "principal": creds.get("principal"),
    }
    if payload.get("offline"):
        return {"status": "passed", "uri": uri_raw, "result": cached, "message": f"PersonAuth cached session: {cached.get('email')}"}
    try:
        info = verify_userinfo(
            str(creds["access_token"]),
            issuer=str(creds.get("issuer") or DEFAULT_ISSUER),
            expected_client_id=str(creds.get("client_id") or DEFAULT_CLIENT_ID),
        )
        safe = {
            "sub": info.get("sub"),
            "email": info.get("email"),
            "email_verified": info.get("email_verified"),
            "client_id": info.get("client_id"),
            "principal": info.get("principal"),
        }
        return {"status": "passed", "uri": uri_raw, "result": safe, "message": f"PersonAuth verified: {safe.get('email')}"}
    except Exception as exc:
        if payload.get("allow_cached") and cached.get("email"):
            return {"status": "passed", "uri": uri_raw, "result": {**cached, "cached_fallback": True}, "message": f"PersonAuth cached fallback: {cached.get('email')}"}
        return {"status": "failed", "uri": uri_raw, "message": f"PersonAuth verification failed: {redact_secrets(str(exc))}"}


def _handle_lockerless(uri_raw: str, path: str, payload: Dict[str, Any], *, dry_run: bool, yes: bool) -> Dict[str, Any]:
    if path == "/metadata":
        meta = list_lockerless_metadata()
        entries = list(meta.get("entries") or [])
        names = [str(e.get("name") or "") for e in entries if e.get("name")][:50]
        ok = bool(meta.get("available"))
        return {
            "status": "passed" if ok else "failed",
            "uri": uri_raw,
            "result": {"available": ok, "count": len(entries), "names": names},
            "message": f"Lockerless metadata entries={len(entries)}" if ok else f"Lockerless unavailable: {meta.get('reason')}",
        }
    if path == "/exec":
        name = str(payload.get("name") or "").strip()
        origin = str(payload.get("origin") or "").strip()
        field = str(payload.get("field") or "").strip()
        env_var = str(payload.get("env_var") or "").strip()
        raw_cmd = payload.get("command")
        if not name or not origin or not field or not env_var or not raw_cmd:
            return {"status": "failed", "uri": uri_raw, "message": "proc://lockerless/exec requires name, origin, field, env_var, and command"}
        cmd_argv = [str(x) for x in raw_cmd] if isinstance(raw_cmd, list) else shlex.split(str(raw_cmd))
        full_cmd = ["lockerless", "exec", "--name", name, "--origin", origin, "--field", field, "--as", env_var, "--", *cmd_argv]
        if dry_run or not yes:
            return {"status": "planned", "uri": uri_raw, "result": {"command": full_cmd}, "message": f"Planned Lockerless exec for {name} ({field})"}
        proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=float(payload.get("timeout_seconds") or 60), check=False)
        return {
            "status": "passed" if proc.returncode == 0 else "failed",
            "uri": uri_raw,
            "result": {
                "returncode": proc.returncode,
                "stdout": redact_secrets(proc.stdout[-800:]),
                "stderr": redact_secrets(proc.stderr[-400:]),
            },
            "message": f"lockerless exec exited {proc.returncode}",
        }
    return {"status": "planned", "uri": uri_raw, "message": f"Unsupported lockerless action {path}"}


def _handle_tellmesh(uri_raw: str, path: str, payload: Dict[str, Any], *, dry_run: bool, yes: bool) -> Dict[str, Any]:
    if path == "/decisions/list":
        ok, status, data = _tellmesh_api_call("GET", "list")
        if not ok:
            return {"status": "failed", "uri": uri_raw, "result": {"http_status": status, "error": _sanitize_tellmesh_obj(data)}, "message": f"TellMesh list failed ({status})"}
        items = data.get("items") or []
        pending = [_sanitize_tellmesh_obj(x) for x in items if isinstance(x, dict) and x.get("status") == "pending"]
        res = {
            "counts": data.get("counts"),
            "role": data.get("role"),
            "can_decide": data.get("can_decide"),
            "pending": pending,
        }
        return {"status": "passed", "uri": uri_raw, "result": res, "message": f"TellMesh decisions: pending={len(pending)}"}
    if path == "/decisions/request":
        if dry_run or not yes:
            return {"status": "planned", "uri": uri_raw, "result": _sanitize_tellmesh_obj(payload), "message": "Planned TellMesh decision request"}
        safe_body = _sanitize_tellmesh_obj(payload)
        ok, status, data = _tellmesh_api_call("POST", "request", body=safe_body)
        if not ok:
            return {"status": "failed", "uri": uri_raw, "result": {"http_status": status, "error": _sanitize_tellmesh_obj(data)}, "message": f"TellMesh request failed ({status})"}
        item = data.get("item") if isinstance(data.get("item"), dict) else {}
        res = {
            "ok": True,
            "request_id": item.get("request_id"),
            "status": item.get("status"),
            "deduplicated": bool(data.get("deduplicated")),
            "portal_url": f"{_resolve_tellmesh_auth()[0]}/login/permissions.html",
        }
        return {"status": "passed", "uri": uri_raw, "result": res, "message": f"TellMesh request submitted: {res.get('request_id')}"}
    if path == "/decisions/claim":
        req_id = str(payload.get("request_id") or "").strip()
        if not req_id:
            return {"status": "failed", "uri": uri_raw, "message": "proc://tellmesh/decisions/claim requires request_id"}
        if dry_run or not yes:
            return {"status": "planned", "uri": uri_raw, "result": {"request_id": req_id}, "message": f"Planned TellMesh claim for {req_id}"}
        ok, status, data = _tellmesh_api_call("POST", "claim", body={"request_id": req_id})
        if not ok:
            return {"status": "failed", "uri": uri_raw, "result": {"http_status": status, "error": _sanitize_tellmesh_obj(data)}, "message": f"TellMesh claim failed ({status})"}
        item = data.get("item") if isinstance(data.get("item"), dict) else {}
        token = str(item.get("approval_receipt") or "").strip()
        secret = lease_tellmesh_grant_hmac() or os.environ.get("OQLLM_TELLMESH_RECEIPT_SECRET", "")
        verified = verify_grant_receipt(token, hmac_secret=secret or None, require_hmac=True)
        res = {
            "claimed": True,
            "receipt_id": verified.get("receipt_id"),
            "approved_by": verified.get("approved_by"),
            "uri_pattern": verified.get("uri_pattern"),
            "expires_at": verified.get("expires_at"),
        }
        return {"status": "passed", "uri": uri_raw, "result": res, "message": f"Claimed & verified TellMesh receipt {res.get('receipt_id')}"}
    return {"status": "planned", "uri": uri_raw, "message": f"Unsupported tellmesh action {path}"}


def _handle_heyasa_status(uri_raw: str) -> Dict[str, Any]:
    raw_path = os.environ.get("HEYASA_DAEMON_STATUS_PATH", "").strip()
    path = Path(raw_path).expanduser() if raw_path else (Path.home() / ".local" / "share" / "heyasa" / "daemon_status.json")
    if not path.is_file():
        return {"status": "failed", "uri": uri_raw, "message": f"HeyAsa daemon_status.json not found at {path}"}
    data = json.loads(path.read_text(encoding="utf-8"))
    uribus_auto = data.get("uribus_autonomy") if isinstance(data.get("uribus_autonomy"), dict) else {}
    tm_dec = uribus_auto.get("tellmesh_decisions") if isinstance(uribus_auto.get("tellmesh_decisions"), dict) else {}
    willman = data.get("willman") if isinstance(data.get("willman"), dict) else {}
    res = {
        "timestamp": data.get("timestamp"),
        "willman_status": willman.get("status"),
        "tellmesh_decisions": {
            "status": tm_dec.get("status"),
            "pending_count": tm_dec.get("pending_count"),
            "approved_count": tm_dec.get("approved_count"),
        },
        "uribus_status": uribus_auto.get("status"),
    }
    return {"status": "passed", "uri": uri_raw, "result": res, "message": f"HeyAsa daemon status={res.get('uribus_status')} willman={res.get('willman_status')}"}


def _load_owner_handoff_module(repo_root: Path) -> Any:
    path = repo_root / ".governance" / "owner_handoff.py"
    if not path.is_file():
        raise FileNotFoundError(f"Pinned owner_handoff controller not found at {path}")
    spec = importlib.util.spec_from_file_location("cotutorial_pinned_owner_handoff", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def execute_tellmesh_verified_owner_handoff(
    *,
    repo_root: str | Path,
    worktree_id: str,
    target_actor: str,
    target_session: str,
    ttl_seconds: int = 3600,
    request_id: Optional[str] = None,
    apply: bool = False,
    tellmesh_receipt: Optional[str] = None,
    hmac_secret: Optional[str] = None,
    owner_handoff_module: Any = None,
) -> Dict[str, Any]:
    """Build an explicit owner_handoff request and apply ONLY with a genuine TellMesh owner-approved receipt."""
    root_path = Path(repo_root).resolve()
    mod = owner_handoff_module or _load_owner_handoff_module(root_path)
    obs = mod.observe(root_path, worktree_id)
    lease_path = root_path / ".subactor" / "leases" / f"{worktree_id}.json"
    raw_lease = lease_path.read_bytes()
    lease = json.loads(raw_lease.decode("utf-8"))
    lease_sha256 = hashlib.sha256(raw_lease).hexdigest()

    request: Dict[str, Any] = {
        "schema": "new-project.owner-handoff/v1",
        "requestId": request_id or f"tellmesh-handoff-{worktree_id[:40]}",
        "worktreeId": worktree_id,
        "ownerActor": str(lease["ownerActor"]),
        "ownerSession": str(lease["ownerSession"]),
        "consent": True,
        "expectedRevision": int(lease["leaseRevision"]),
        "expectedFencingToken": int(lease["fencingToken"]),
        "expectedLeaseSha256": lease_sha256,
        "expectedHeadSha": str(obs["head"]),
        "expectedDirtySha256": str(obs["dirty"]),
        "expectedIntentSha256": str(obs["intent"]),
        "expectedScopeHash": str(obs["scope"]),
        "primaryCheckout": str(obs["primaryCheckout"]),
        "repositoryRef": str(obs["repositoryRef"]),
        "targetOwnerActor": str(target_actor),
        "targetOwnerSession": str(target_session),
        "ttlSeconds": int(ttl_seconds),
    }
    request_digest = hashlib.sha256((json.dumps(request, sort_keys=True, indent=2) + "\n").encode("utf-8")).hexdigest()

    if not apply:
        plan = mod.handoff(root_path, request, apply=False)
        return {
            "status": "planned",
            "grantsAuthority": False,
            "requestDigest": request_digest,
            "request": request,
            "plan": plan,
        }

    if not tellmesh_receipt or not str(tellmesh_receipt).strip():
        raise ValueError("Genuine TellMesh portal owner receipt is required for owner_handoff apply=True")

    secret = hmac_secret or os.environ.get("OQLLM_TELLMESH_RECEIPT_SECRET", "") or lease_tellmesh_grant_hmac()
    payload = verify_grant_receipt(str(tellmesh_receipt).strip(), hmac_secret=secret, require_hmac=True)
    if payload.get("delegated_by") == "subactor-owner-delegation":
        raise ValueError("Standing agent delegation receipts cannot authorize owner_handoff apply=True")
    if payload.get("issuer") != "tellmesh-permissions":
        raise ValueError("owner_handoff apply=True requires issuer=='tellmesh-permissions'")
    approved_by = str(payload.get("approved_by") or "").strip()
    principal = str(payload.get("principal") or "").strip()
    if not approved_by or approved_by == principal:
        raise ValueError("owner_handoff apply=True requires distinct human approved_by != principal")
    receipt_plan_hash = str(payload.get("plan_hash") or "").strip().lower()
    if receipt_plan_hash != request_digest:
        raise ValueError(f"TellMesh receipt plan_hash {receipt_plan_hash!r} does not match requestDigest {request_digest!r}")

    receipt_id = str(payload.get("receipt_id") or "").strip() or "tellmesh-verified"
    auth_doc = {
        "schema": "cotutorial.tellmesh-owner-handoff-auth/v1",
        "receipt_id": receipt_id,
        "issuer": payload.get("issuer"),
        "approved_by": approved_by,
        "principal": principal,
        "plan_hash": receipt_plan_hash,
        "receipt_sha256": hashlib.sha256(str(tellmesh_receipt).strip().encode("utf-8")).hexdigest(),
    }

    def verifier(req: Dict[str, Any], auth_payload: Dict[str, Any]) -> Dict[str, Any]:
        expected_digest = hashlib.sha256((json.dumps(req, sort_keys=True, indent=2) + "\n").encode("utf-8")).hexdigest()
        if str(auth_payload.get("plan_hash") or "").strip().lower() != expected_digest:
            raise ValueError("Authorization plan_hash mismatch during verifier check")
        re_verified = verify_grant_receipt(str(tellmesh_receipt).strip(), hmac_secret=secret, require_hmac=True)
        if str(re_verified.get("plan_hash") or "").strip().lower() != expected_digest:
            raise ValueError("TellMesh receipt plan_hash mismatch during verifier re-check")
        return {"requestDigest": expected_digest, "verificationRef": f"tellmesh:{receipt_id}"}

    with tempfile.TemporaryFile(mode="w+b") as tmp:
        tmp.write((json.dumps(auth_doc, sort_keys=True, indent=2) + "\n").encode("utf-8"))
        tmp.flush()
        os.lseek(tmp.fileno(), 0, os.SEEK_SET)
        res = mod.handoff(root_path, request, apply=True, authorization_fd=tmp.fileno(), verifier=verifier)

    return {
        "status": "passed",
        "requestDigest": request_digest,
        "verificationRef": f"tellmesh:{receipt_id}",
        "handoff": res,
    }


def _plesk_payload_secret_key(value: Any, path: str = "") -> Optional[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).strip().lower()
            child = f"{path}.{key}" if path else str(key)
            if any(part in lowered for part in _PLESK_SECRET_KEY_PARTS):
                return child
            nested = _plesk_payload_secret_key(item, child)
            if nested:
                return nested
    elif isinstance(value, list):
        for index, item in enumerate(value):
            nested = _plesk_payload_secret_key(item, f"{path}[{index}]")
            if nested:
                return nested
    return None


def _redact_plesk_result(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _redact_plesk_result(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_plesk_result(item) for item in value]
    if isinstance(value, str):
        return redact_secrets(value)
    return value


def _handle_plesk_uri(
    uri_raw: str,
    payload: Dict[str, Any],
    *,
    dry_run: bool,
    yes: bool,
    timeout: float = 120.0,
) -> Dict[str, Any]:
    bad_key = _plesk_payload_secret_key(payload)
    if bad_key:
        return {
            "status": "failed",
            "uri": uri_raw,
            "message": f"Plesk URI payload must not contain credential field {bad_key!r}; lease credentials through the connector vault.",
        }
    encoded_payload = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    if dry_run or not yes:
        return {
            "status": "planned",
            "uri": uri_raw,
            "result": {"executor": "urirun", "payload_fields": sorted(payload.keys()), "execute": False},
            "message": f"Planned Plesk connector dispatch via urirun for {uri_raw} (pass --yes to execute).",
        }
    binary = shutil.which("urirun")
    if not binary:
        return {"status": "failed", "uri": uri_raw, "message": "urirun binary not found on PATH"}
    command = [binary, "run", uri_raw, "--payload", encoded_payload, "--entry-points", "--execute", "--confirm"]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {"status": "failed", "uri": uri_raw, "message": f"urirun Plesk dispatch timed out after {timeout:g}s"}
    except Exception as exc:
        return {"status": "failed", "uri": uri_raw, "message": f"urirun Plesk dispatch failed to start: {redact_secrets(str(exc))}"}
    stdout = redact_secrets(proc.stdout[-8000:])
    stderr = redact_secrets(proc.stderr[-1000:])
    parsed: Any = None
    try:
        parsed = json.loads(stdout)
    except ValueError:
        parsed = None
    ok = proc.returncode == 0
    if isinstance(parsed, dict) and parsed.get("ok") is False:
        ok = False
    result: Dict[str, Any] = {
        "executor": "urirun",
        "returncode": int(proc.returncode),
    }
    if parsed is not None:
        result["data"] = _redact_plesk_result(parsed)
    elif stdout.strip():
        result["stdout"] = stdout
    if stderr.strip():
        result["stderr"] = stderr
    return {
        "status": "passed" if ok else "failed",
        "uri": uri_raw,
        "result": result,
        "message": f"urirun Plesk connector {'succeeded' if ok else 'failed'} (rc={proc.returncode}).",
    }


def dispatch_ecosystem_uri(
    uri_raw: str,
    payload: Dict[str, Any],
    *,
    dry_run: bool = False,
    yes: bool = False,
) -> Optional[Dict[str, Any]]:
    """Dispatch `proc://personauth|lockerless|tellmesh|heyasa|governance/...` and `plesk://` via urirun; returns None if unhandled."""
    if not any(uri_raw.startswith(prefix) for prefix in _FORBIDDEN_ECOSYSTEM_PREFIXES):
        return None
    parsed = urllib.parse.urlsplit(uri_raw)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/")

    if uri_raw.startswith("plesk://"):
        return _handle_plesk_uri(uri_raw, payload, dry_run=dry_run, yes=yes)
    if host == "personauth" and path == "/whoami":
        return _handle_personauth_whoami(uri_raw, payload)
    if host == "lockerless":
        return _handle_lockerless(uri_raw, path, payload, dry_run=dry_run, yes=yes)
    if host == "tellmesh":
        return _handle_tellmesh(uri_raw, path, payload, dry_run=dry_run, yes=yes)
    if host == "heyasa" and path == "/status":
        return _handle_heyasa_status(uri_raw)
    if host == "governance" and path == "/owner-handoff/apply":
        do_apply = bool(yes and not dry_run and not payload.get("plan_only"))
        res = execute_tellmesh_verified_owner_handoff(
            repo_root=str(payload["repo_root"]),
            worktree_id=str(payload["worktree_id"]),
            target_actor=str(payload.get("target_actor") or "agent:antigravity"),
            target_session=str(payload.get("target_session") or "cotutorial-handoff"),
            ttl_seconds=int(payload.get("ttl_seconds") or 3600),
            request_id=payload.get("request_id"),
            apply=do_apply,
            tellmesh_receipt=payload.get("tellmesh_receipt"),
        )
        return {
            "status": "passed" if res.get("status") == "passed" else "planned",
            "uri": uri_raw,
            "result": res,
            "message": f"owner_handoff {res.get('status')} (requestDigest={res.get('requestDigest')[:12]}...)",
        }
    return None
