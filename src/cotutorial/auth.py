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


def verify_grant_receipt(
    receipt_token: str,
    *,
    required_uri: Optional[str] = None,
    required_effect: Optional[str] = None,
    hmac_secret: Optional[str] = None,
    now: Optional[int] = None,
) -> Dict[str, Any]:
    """Validate tellmesh.grant-receipt/v1 (`tmrcpt1.<b64url>` or `<payload>.<sig>`)."""
    if not isinstance(receipt_token, str) or not receipt_token.startswith("tmrcpt1."):
        raise ValueError("TellMesh grant receipt must start with 'tmrcpt1.'")
    parts = receipt_token.split(".")
    if len(parts) not in (2, 3):
        raise ValueError("Invalid TellMesh grant receipt framing")
    payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("schema") != "tellmesh.grant-receipt/v1":
        raise ValueError("Unsupported TellMesh grant receipt schema")

    ts = int(now if now is not None else time.time())
    exp = payload.get("expires_at")
    if isinstance(exp, (int, float)) and ts > int(exp):
        raise ValueError("TellMesh grant receipt expired")

    if required_uri:
        pattern = str(payload.get("uri_pattern") or payload.get("uri") or "")
        if not pattern or not fnmatch.fnmatchcase(required_uri, pattern):
            raise ValueError(f"TellMesh grant URI mismatch: {required_uri!r} not covered by {pattern!r}")

    if required_effect:
        effects = payload.get("effects") or []
        if required_effect not in effects:
            raise ValueError(f"TellMesh grant lacks required effect {required_effect!r}")

    secret = hmac_secret or os.environ.get("OQLLM_TELLMESH_RECEIPT_SECRET", "")
    if secret and len(parts) == 3:
        expected = hmac.new(secret.encode("utf-8"), parts[1].encode("ascii"), hashlib.sha256).digest()
        actual = _b64url_decode(parts[2])
        if not hmac.compare_digest(expected, actual):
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


def build_tellmesh_permission_url(uri: str, *, effect: str = "exec", reason: str = "") -> str:
    params = urllib.parse.urlencode({"pregrant_uri": uri, "effect": effect, "reason": reason[:200]})
    return f"https://tellmesh.com/login/permissions.html?{params}"


def build_tellmesh_twinerd_connect_url(*, portal: str = "user-cotutorial-com", ttl: str = "7d") -> str:
    params = urllib.parse.urlencode({"portal": portal, "scope": "resources", "ttl": ttl, "group": "twinerd"})
    return f"https://tellmesh.com/login/connect.html?{params}"


def list_lockerless_metadata() -> Dict[str, Any]:
    """List Lockerless secret entry names/fields/origins without reading secret values."""
    creds_path = Path.home() / ".config" / "lockerless" / "credentials.json"
    if not creds_path.is_file():
        return {"available": False, "reason": "lockerless_not_configured", "entries": []}
    try:
        res = subprocess.run(["lockerless", "list", "--json"], capture_output=True, text=True, timeout=10, check=False)
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            items = data.get("secrets") or data.get("entries") or (data if isinstance(data, list) else [])
            return {
                "available": True,
                "entries": [
                    {"name": str(e.get("name", "")), "fields": list(e.get("fields") or []), "origins": list(e.get("origins") or [])}
                    for e in items if isinstance(e, dict)
                ],
            }
    except Exception:
        pass
    try:
        creds = json.loads(creds_path.read_text(encoding="utf-8"))
        base = (creds.get("base") or "https://lockerless.com").rstrip("/")
        tok = creds.get("token")
        if tok:
            req = urllib.request.Request(
                f"{base}/api/secrets", headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"}, method="GET",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            items = data.get("secrets") or data.get("entries") or []
            return {
                "available": True,
                "entries": [
                    {"name": str(e.get("name", "")), "fields": list(e.get("fields") or []), "origins": list(e.get("origins") or [])}
                    for e in items if isinstance(e, dict)
                ],
            }
    except Exception as exc:
        return {"available": False, "reason": str(exc), "entries": []}
    return {"available": False, "reason": "lockerless_unreachable", "entries": []}
