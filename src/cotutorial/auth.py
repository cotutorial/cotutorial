"""PersonAuth OIDC / RFC 8628 Device Grant, TellMesh grant receipts, and Lockerless metadata."""

from __future__ import annotations

import base64
import fnmatch
import hashlib
import hmac
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_ISSUER = "https://personauth.com"
DEFAULT_CLIENT_ID = "cotutorial-cli"


def config_dir() -> Path:
    custom = os.environ.get("COTUTORIAL_CONFIG_DIR")
    if custom:
        return Path(custom).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "cotutorial"


def credentials_path() -> Path:
    return config_dir() / "credentials.json"


def _http_form(url: str, form: Dict[str, str], timeout: float = 15.0) -> tuple[int, Dict[str, Any]]:
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"error": f"http_{exc.code}", "error_description": raw[:300]}
        return exc.code, payload


def _http_get_json(url: str, token: str | None = None, timeout: float = 15.0) -> tuple[int, Dict[str, Any]]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"error": f"http_{exc.code}", "error_description": raw[:300]}
        return exc.code, payload


def derive_principal(issuer: str, sub: str) -> str:
    digest = hashlib.sha256(f"{issuer.rstrip('/')}\0{sub}".encode("utf-8")).hexdigest()
    return f"pa:{digest}"


def verify_userinfo(
    token: str,
    *,
    issuer: str = DEFAULT_ISSUER,
    expected_client_id: str = DEFAULT_CLIENT_ID,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    base = issuer.rstrip("/")
    status, info = _http_get_json(f"{base}/oauth/userinfo", token=token, timeout=timeout)
    if status != 200:
        raise RuntimeError(f"PersonAuth userinfo rejected token (status={status}): {info.get('error', 'unknown')}")
    if info.get("client_id") != expected_client_id:
        raise RuntimeError(f"PersonAuth audience mismatch: expected client_id={expected_client_id!r}, got {info.get('client_id')!r}")
    if info.get("email_verified") is not True or not str(info.get("sub") or "").strip():
        raise RuntimeError("PersonAuth account lacks verified email or sub")
    info["principal"] = derive_principal(base, str(info["sub"]))
    return info


def start_device_flow(
    *,
    issuer: str = DEFAULT_ISSUER,
    client_id: str = DEFAULT_CLIENT_ID,
    scope: str = "openid email",
    timeout: float = 15.0,
) -> Dict[str, Any]:
    base = issuer.rstrip("/")
    status, payload = _http_form(f"{base}/oauth/device", {"client_id": client_id, "scope": scope}, timeout=timeout)
    if status != 200 or not payload.get("device_code"):
        raise RuntimeError(f"PersonAuth device start failed (status={status}): {payload}")
    return payload


def poll_device_token(
    device_code: str,
    *,
    issuer: str = DEFAULT_ISSUER,
    client_id: str = DEFAULT_CLIENT_ID,
    interval: int = 5,
    expires_in: int = 600,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    base = issuer.rstrip("/")
    deadline = time.monotonic() + max(10, int(expires_in))
    wait_s = max(1, int(interval))
    while time.monotonic() < deadline:
        status, payload = _http_form(
            f"{base}/oauth/token",
            {"grant_type": "urn:ietf:params:oauth:grant-type:device_code", "device_code": device_code, "client_id": client_id},
            timeout=timeout,
        )
        if status == 200 and payload.get("access_token"):
            token = str(payload["access_token"])
            info = verify_userinfo(token, issuer=base, expected_client_id=client_id, timeout=timeout)
            save_credentials({
                "issuer": base, "client_id": client_id, "access_token": token,
                "sub": info.get("sub"), "email": info.get("email"), "principal": info.get("principal"),
                "scope": payload.get("scope", "openid email"), "saved_at": int(time.time()),
            })
            return info
        err = payload.get("error")
        if err == "authorization_pending":
            time.sleep(wait_s)
            continue
        if err == "slow_down":
            wait_s += 5
            time.sleep(wait_s)
            continue
        raise RuntimeError(f"PersonAuth device login failed: {err or status} ({payload.get('error_description', '')})")
    raise TimeoutError("PersonAuth device login timed out before approval")


def save_credentials(record: Dict[str, Any]) -> Path:
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(record, indent=2) + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return path


def load_credentials() -> Optional[Dict[str, Any]]:
    path = credentials_path()
    if not path.is_file() or path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def logout(*, timeout: float = 10.0) -> bool:
    creds = load_credentials()
    path = credentials_path()
    if creds and creds.get("access_token"):
        base = str(creds.get("issuer") or DEFAULT_ISSUER).rstrip("/")
        client_id = str(creds.get("client_id") or DEFAULT_CLIENT_ID)
        try:
            _http_form(f"{base}/oauth/revoke", {"token": str(creds["access_token"]), "client_id": client_id}, timeout=timeout)
        except Exception:
            pass
    if path.exists():
        path.unlink()
        return True
    return False


def _b64url_decode(data: str) -> bytes:
    pad = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _parse_expiry_epoch(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, str) and (text := value.strip()):
        try:
            dt = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        except ValueError as exc:
            raise ValueError("Invalid TellMesh grant receipt expires_at") from exc
        if dt.tzinfo is None:
            raise ValueError("Invalid TellMesh grant receipt expires_at")
        return int(dt.astimezone(timezone.utc).timestamp())
    raise ValueError("Invalid TellMesh grant receipt expires_at")


def _canonical_portal_receipt_bytes(payload: Dict[str, Any]) -> bytes:
    without_sig = {k: v for k, v in payload.items() if k != "signature"}
    return json.dumps(without_sig, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def lease_tellmesh_grant_hmac() -> Optional[str]:
    """Lease the TellMesh grant HMAC key from Lockerless in memory without logging or printing it."""
    try:
        proc = subprocess.run(
            [
                "lockerless",
                "lease",
                "--name",
                "tellmesh-grant-hmac",
                "--origin",
                "https://tellmesh.com",
                "--field",
                "api_key",
                "--purpose",
                "cotutorial-verify-grant",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout)
        secret = data.get("secret") if isinstance(data, dict) else None
        return secret if isinstance(secret, str) and secret else None
    except Exception:
        return None


def verify_grant_receipt(
    receipt_token: str,
    *,
    required_uri: Optional[str] = None,
    required_effect: Optional[str] = None,
    hmac_secret: Optional[str] = None,
    require_hmac: bool = False,
    now: Optional[int] = None,
) -> Dict[str, Any]:
    """Validate tellmesh.grant-receipt/v1 (`tmrcpt1.<b64url>` Format A or `tmrcpt1.<b64>.<sig>` Format B)."""
    if not isinstance(receipt_token, str) or not receipt_token.startswith("tmrcpt1."):
        raise ValueError("TellMesh grant receipt must start with 'tmrcpt1.'")
    parts = receipt_token.split(".")
    if len(parts) not in (2, 3):
        raise ValueError("Invalid TellMesh grant receipt framing")
    payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("schema") != "tellmesh.grant-receipt/v1":
        raise ValueError("Unsupported TellMesh grant receipt schema")

    ts = int(now if now is not None else time.time())
    exp = _parse_expiry_epoch(payload.get("expires_at"))
    if exp is not None and ts > exp:
        raise ValueError("TellMesh grant receipt expired")

    approved_by = str(payload.get("approved_by") or "").strip()
    principal = str(payload.get("principal") or "").strip()
    if approved_by and principal and approved_by == principal:
        raise ValueError("TellMesh grant self-approval denied")

    if required_uri:
        pattern = str(payload.get("uri_pattern") or payload.get("uri") or "")
        if not pattern or not fnmatch.fnmatchcase(required_uri, pattern):
            raise ValueError(f"TellMesh grant URI mismatch: {required_uri!r} not covered by {pattern!r}")

    if required_effect:
        effects = {str(e) for e in (payload.get("effects") or [])}
        aliases = {"exec": {"exec", "execute"}, "execute": {"exec", "execute"}}
        accepted = aliases.get(required_effect, {required_effect})
        if not (effects & accepted):
            raise ValueError(f"TellMesh grant lacks required effect {required_effect!r}")

    secret = hmac_secret or os.environ.get("OQLLM_TELLMESH_RECEIPT_SECRET", "")
    if require_hmac and not secret:
        raise ValueError("TellMesh grant HMAC secret required for verification")
    if len(parts) == 3 and secret:
        expected = hmac.new(secret.encode("utf-8"), parts[1].encode("ascii"), hashlib.sha256).digest()
        actual = _b64url_decode(parts[2])
        if not hmac.compare_digest(expected, actual):
            raise ValueError("TellMesh grant HMAC signature invalid")
    elif len(parts) == 2 and secret:
        embedded_sig = str(payload.get("signature") or "").strip().lower()
        if not embedded_sig:
            raise ValueError("TellMesh portal grant missing embedded signature")
        expected_hex = hmac.new(
            secret.encode("utf-8"), _canonical_portal_receipt_bytes(payload), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected_hex, embedded_sig):
            raise ValueError("TellMesh grant HMAC signature invalid")

    return payload


def verify_twinerd_grant(
    receipt_token: str,
    *,
    device_id: str = "twinerd-vm",
    kvm_uri: Optional[str] = None,
    hmac_secret: Optional[str] = None,
    now: Optional[int] = None,
) -> Dict[str, Any]:
    """Verify TellMesh grant covers Twinerd VM/KVM operations."""
    target_uri = kvm_uri or f"proc://device/{device_id}/twinerd/demo"
    try:
        return verify_grant_receipt(
            receipt_token, required_uri=target_uri, required_effect="exec", hmac_secret=hmac_secret, now=now,
        )
    except ValueError:
        if kvm_uri and kvm_uri.startswith("kvm://"):
            return verify_grant_receipt(
                receipt_token, required_uri=f"proc://device/{device_id}/twinerd/demo",
                required_effect="exec", hmac_secret=hmac_secret, now=now,
            )
        raise


def build_tellmesh_permission_url(
    uri: str,
    *,
    effect: str = "exec",
    reason: str = "",
    request_id: Optional[str] = None,
    mode: Optional[str] = None,
) -> str:
    if request_id:
        query: Dict[str, str] = {"request": str(request_id).strip()}
        if mode:
            query["mode"] = str(mode).strip()
        return f"https://tellmesh.com/login/permissions.html?{urllib.parse.urlencode(query)}"
    params = urllib.parse.urlencode({"pregrant_uri": uri, "effect": effect, "reason": reason[:200]})
    return f"https://tellmesh.com/login/permissions.html?{params}"


def build_tellmesh_twinerd_connect_url(*, portal: str = "user-cotutorial-com", ttl: str = "7d") -> str:
    params = urllib.parse.urlencode({"portal": portal, "scope": "resources", "ttl": ttl, "group": "twinerd"})
    return f"https://tellmesh.com/login/connect.html?{params}"


def _normalize_lockerless_entries(data: Any, *, source: str) -> Dict[str, Any]:
    items = (
        (data.get("secrets") or data.get("entries") or [])
        if isinstance(data, dict)
        else (data if isinstance(data, list) else [])
    )
    entries = []
    for item in items:
        if not isinstance(item, dict):
            continue
        origins = list(item.get("origins") or ([] if not item.get("origin") else [item.get("origin")]))
        row: Dict[str, Any] = {
            "name": str(item.get("name", "")),
            "fields": list(item.get("fields") or []),
            "origins": origins,
        }
        for ts_key in ("updated_at", "created_at", "expires_at"):
            if item.get(ts_key) is not None:
                row[ts_key] = item[ts_key]
        entries.append(row)
    return {"available": True, "source": source, "entries": entries}


def _resolve_lockerless_auth() -> tuple[str, Optional[str]]:
    env_tok = os.environ.get("LOCKERLESS_TOKEN", "").strip() or None
    env_base = (os.environ.get("LOCKERLESS_BASE_URL") or os.environ.get("LOCKERLESS_URL") or "https://lockerless.com").rstrip("/")
    creds_path = Path.home() / ".config" / "lockerless" / "credentials.json"
    if creds_path.is_file():
        try:
            creds = json.loads(creds_path.read_text(encoding="utf-8"))
            base = str(creds.get("base") or env_base).rstrip("/")
            tok = str(creds.get("token") or env_tok or "").strip() or None
            return base, tok
        except Exception:
            pass
    return env_base, env_tok


_CREDENTIAL_TYPES_CACHE: Dict[str, Any] = {"value": None}


def lockerless_credential_types() -> Dict[str, Dict[str, Any]]:
    """Credential-type schema (required/optional fields per type), read once per process.

    Metadata only: no secret value is read. An empty mapping means the schema is unknown,
    so callers degrade to a plain message instead of guessing which fields a type accepts.
    """
    cached = _CREDENTIAL_TYPES_CACHE.get("value")
    if isinstance(cached, dict):
        return cached
    result: Dict[str, Dict[str, Any]] = {}
    try:
        res = subprocess.run(["lockerless", "types"], capture_output=True, text=True, timeout=10, check=False)
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            for item in data.get("types") or []:
                if not isinstance(item, dict):
                    continue
                type_id = str(item.get("id") or "").strip()
                if not type_id:
                    continue
                result[type_id] = {
                    "required": [str(f) for f in (item.get("required") or [])],
                    "optional": [str(f) for f in (item.get("optional") or [])],
                }
    except (OSError, ValueError, subprocess.SubprocessError):
        result = {}
    _CREDENTIAL_TYPES_CACHE["value"] = result
    return result


def list_lockerless_metadata() -> Dict[str, Any]:
    """List Lockerless secret entry names/fields/origins without reading secret values."""
    base, tok = _resolve_lockerless_auth()
    creds_path = Path.home() / ".config" / "lockerless" / "credentials.json"
    if not tok and not creds_path.is_file():
        return {"available": False, "reason": "lockerless_not_configured", "entries": []}

    if tok:
        try:
            from lockerless.client import Client  # type: ignore

            client = Client(base, tok)
            data = client.call("secret.list")
            return _normalize_lockerless_entries(data, source="lockerless-py")
        except ImportError:
            pass
        except Exception:
            pass

    if creds_path.is_file():
        try:
            res = subprocess.run(["lockerless", "list", "--json"], capture_output=True, text=True, timeout=10, check=False)
            if res.returncode == 0 and res.stdout.strip():
                return _normalize_lockerless_entries(json.loads(res.stdout), source="lockerless-cli")
        except Exception:
            pass

    if tok:
        try:
            req = urllib.request.Request(
                f"{base}/api/v1/secrets",
                headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return _normalize_lockerless_entries(data, source="lockerless-rest")
        except Exception as exc:
            return {"available": False, "reason": str(exc), "entries": []}
    return {"available": False, "reason": "lockerless_unreachable", "entries": []}


def list_lockerless_stale() -> Dict[str, Any]:
    """Query native Lockerless `stale.list` policy check without reading secret values."""
    base, tok = _resolve_lockerless_auth()
    creds_path = Path.home() / ".config" / "lockerless" / "credentials.json"
    if not tok and not creds_path.is_file():
        return {"available": False, "reason": "lockerless_not_configured", "stale": [], "summary": {}}

    def _norm(data: Any, *, source: str) -> Dict[str, Any]:
        doc = data if isinstance(data, dict) else {}
        return {
            "available": True,
            "source": source,
            "threshold_days": doc.get("threshold_days"),
            "summary": dict(doc.get("summary") or {}),
            "stale": list(doc.get("stale") or []),
        }

    if tok:
        try:
            from lockerless.client import Client  # type: ignore

            client = Client(base, tok)
            return _norm(client.call("stale.list"), source="lockerless-py")
        except ImportError:
            pass
        except Exception:
            pass

    if creds_path.is_file():
        try:
            res = subprocess.run(
                ["lockerless", "uri", "proc://lockerless/stale/list", "--json"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return _norm(json.loads(res.stdout), source="lockerless-cli")
        except Exception:
            pass

    if tok:
        try:
            req = urllib.request.Request(
                f"{base}/api/v1/stale",
                headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                return _norm(json.loads(resp.read().decode("utf-8")), source="lockerless-rest")
        except Exception as exc:
            return {"available": False, "reason": str(exc), "stale": [], "summary": {}}
    return {"available": False, "reason": "lockerless_unreachable", "stale": [], "summary": {}}


def call_lockerless_operation(
    op_id: str,
    arguments: Optional[Dict[str, Any]] = None,
    *,
    via: str = "auto",
) -> Dict[str, Any]:
    """Invoke a Lockerless contract operation safely across lockerless-py, A2A, or CLI with CONF-11 guards."""
    from cotutorial.contracts import classify_secret_plane_policy, load_lockerless_contract

    args = dict(arguments or {})
    lk = load_lockerless_contract()
    op = next((row for row in lk["operations"] if row.get("id") == op_id), None)
    if op is None:
        return {"ok": False, "error": "unknown_operation", "status": 404, "operation": op_id}

    policy = classify_secret_plane_policy(op)
    if via == "uribus" and policy["bus_policy"] == "refuse_ephemeral_guard":
        return {
            "ok": False,
            "error": "not_on_bus",
            "status": 405,
            "operation": op_id,
            "uri": op.get("uri"),
            "secret_plane": policy,
        }

    base, tok = _resolve_lockerless_auth()
    if via in ("a2a", "auto") and via == "a2a":
        from lockerless import a2a as lk_a2a  # type: ignore
        from lockerless.client import Client  # type: ignore

        client = Client(base, tok)
        return {"ok": True, "source": "lockerless-a2a", "secret_plane": policy, "result": lk_a2a.send(client, operation=op_id, arguments=args)}

    if via in ("client", "auto", "uribus"):
        try:
            from lockerless.client import Client  # type: ignore

            client = Client(base, tok)
            res = client.call(op_id, **args)
            return {"ok": True, "source": "lockerless-py", "secret_plane": policy, "result": res}
        except ImportError:
            if via == "client":
                return {"ok": False, "error": "lockerless_py_not_installed", "status": 500}
        except Exception as exc:
            if via == "client":
                return {"ok": False, "error": "lockerless_client_error", "message": str(exc), "status": 502}

    uri = str(op.get("uri") or "")
    if not uri:
        return {"ok": False, "error": "missing_operation_uri", "status": 500}
    cmd = ["lockerless", "uri", uri, "--json"]
    for k, v in args.items():
        if v is not None:
            cmd.extend([f"--{k.replace('_', '-')}", str(v)])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    except Exception as exc:
        return {"ok": False, "error": "lockerless_cli_unavailable", "message": str(exc), "status": 502}
    if proc.returncode != 0:
        return {"ok": False, "error": "lockerless_cli_error", "message": (proc.stderr or proc.stdout).strip()[:200], "status": 502}
    try:
        parsed = json.loads(proc.stdout)
    except ValueError:
        parsed = {"raw": proc.stdout.strip()}
    return {"ok": True, "source": "lockerless-cli", "secret_plane": policy, "result": parsed}
