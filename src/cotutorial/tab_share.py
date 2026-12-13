"""One-step browser tab session sharing (Lockerless secret plane + TellMesh ACL -> url.twinerd.com) and `lockerless find` bridge."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import urllib.error
import urllib.parse
import urllib.request

from cotutorial.auth import load_credentials
from cotutorial.browser_picker import (
    _extract_firefox_session_bundle,
    resolve_live_twinerd_display,
    select_browser_and_tab,
)
from cotutorial.ops_bridge import _resolve_tellmesh_auth
from cotutorial.secret_relay import list_recent_browser_tabs

_SENSITIVE_QUERY_KEYS = frozenset({
    "token",
    "access_token",
    "refresh_token",
    "session",
    "session_id",
    "key",
    "code",
    "auth",
    "ionospanelid",
    "secret",
    "pass",
    "password",
    "sig",
    "signature",
})

_FORBIDDEN_PAYLOAD_KEYS = frozenset({
    "cookie",
    "cookies",
    "credential",
    "credentials",
    "password",
    "passwd",
    "privatekey",
    "private_key",
    "secret",
    "secret_value",
    "session_key",
    "storage_json",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
})

_FORBIDDEN_VALUE_PREFIXES = (
    "pa_at_",
    "pa_sess_",
    "lk_svc_",
    "lk_sess_",
    "lk_exec_",
    "tmrcpt1.",
)

_SCOPE_DOMAIN_RE = re.compile(r"\A[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}\Z")
_SCOPE_SEG_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\Z")
_PA_SUB_RE = re.compile(r"\Apa_[0-9a-f]{24}\Z")
_EMAIL_RE = re.compile(r"\A[^@\s<>'\"]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}\Z")
_SAFE_ENTRY_RE = re.compile(r"[^A-Za-z0-9._:-]+")
_SHARE_ID_RE = re.compile(r"\Atbs_[a-f0-9]{16,48}\Z")


def normalize_scope_uri(raw: str) -> str:
    """Validate and canonicalize a 3..5 segment `wellmanifest/scope` URI."""
    text = str(raw or "").strip()
    if text.lower().startswith("scope://"):
        text = text[len("scope://"):]
    parts = [p.strip().lower() for p in text.split("/") if p.strip() != ""]
    if len(parts) < 3 or len(parts) > 5:
        raise ValueError("scope must contain 3 to 5 segments: domain/org/project[/workspace[/user]].")
    domain = parts[0]
    if not _SCOPE_DOMAIN_RE.match(domain):
        raise ValueError(f"Invalid domain segment in scope: {domain!r}.")
    for seg in parts[1:]:
        if not _SCOPE_SEG_RE.match(seg):
            raise ValueError(f"Invalid scope segment: {seg!r}.")
    return "scope://" + "/".join(parts)


def normalize_allowed_users(raw: Union[str, Sequence[str]]) -> List[str]:
    """Normalize and validate recipient identifiers (email or `pa_<24hex>`, zero wildcards)."""
    if isinstance(raw, str):
        items = [part for part in re.split(r"[\s,;]+", raw.strip()) if part]
    elif isinstance(raw, (list, tuple)):
        items = []
        for entry in raw:
            if not isinstance(entry, str):
                raise ValueError("Each allowed_users entry must be a string.")
            items.extend(part for part in re.split(r"[\s,;]+", entry.strip()) if part)
    else:
        raise ValueError("allowed_users must be a comma-separated string or list of strings.")

    clean: List[str] = []
    seen: set[str] = set()
    for item in items:
        norm = item.strip().lower()
        if not norm:
            continue
        if "*" in norm or len(norm) > 120:
            raise ValueError(f"Invalid recipient in allowed_users: {item!r}.")
        if not (_PA_SUB_RE.match(norm) or _EMAIL_RE.match(norm)):
            raise ValueError(f"Invalid email or pa_... subject in allowed_users: {item!r}.")
        if norm not in seen:
            seen.add(norm)
            clean.append(norm)
    if not clean:
        raise ValueError("Provide at least one explicit recipient in allowed_users (no wildcards).")
    if len(clean) > 50:
        raise ValueError("Maximum 50 recipients are allowed per tab share.")
    return clean


def sanitize_target_url(raw: str, *, strip_query: bool = False) -> str:
    """Ensure HTTPS URL without userinfo, fragment, or sensitive query parameters."""
    text = str(raw or "").strip()
    if not text or len(text) > 2048:
        raise ValueError("target_url must be a non-empty HTTPS URL (<= 2048 chars).")
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("target_url must use https:// without embedded credentials.")
    path = parsed.path or "/"
    query_str = ""
    if not strip_query and parsed.query:
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        kept = [(k, v) for k, v in pairs if k.lower() not in _SENSITIVE_QUERY_KEYS]
        if kept:
            query_str = urllib.parse.urlencode(kept)
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return urllib.parse.urlunsplit(("https", netloc, path, query_str, ""))


def assert_secret_free_payload(obj: Any, path: str = "payload") -> None:
    """Enforce SCOPE-SECRET-001 before any TellMesh API transmission."""
    if isinstance(obj, str):
        low = obj.strip().lower()
        for prefix in _FORBIDDEN_VALUE_PREFIXES:
            if prefix in low:
                raise ValueError(f"SCOPE-SECRET-001: forbidden token prefix at {path}.")
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k).strip().lower()
            if key_str in _FORBIDDEN_PAYLOAD_KEYS:
                raise ValueError(f"SCOPE-SECRET-001: forbidden secret field '{key_str}' at {path}.")
            assert_secret_free_payload(v, f"{path}.{key_str}")
        return
    if isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            assert_secret_free_payload(item, f"{path}[{idx}]")


def _default_lockerless_entry(target_url: str, custom_name: str = "") -> Tuple[str, str]:
    parsed = urllib.parse.urlparse(target_url)
    host = (parsed.hostname or "tab").lower()
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    origin = f"https://{netloc}"
    raw_name = custom_name.strip() or f"tab-session-{host}"
    safe_name = _SAFE_ENTRY_RE.sub("-", raw_name).strip("-")[:128]
    if not safe_name:
        safe_name = "tab-session"
    return safe_name, origin


def store_tab_session_in_lockerless(
    url: str,
    *,
    entry_name: str = "",
    browser: str = "auto",
    store_session: bool = True,
    dry_run: bool = False,
    home: Optional[Path] = None,
    subprocess_runner: Any = None,
) -> Dict[str, Any]:
    """Extract domain-scoped browser session in-memory and pipe it via stdin to `lockerless put --value-stdin`."""
    safe_url = sanitize_target_url(url)
    safe_name, origin = _default_lockerless_entry(safe_url, entry_name)
    chosen_browser = (browser or "auto").strip().lower()
    if not store_session:
        return {
            "stored": False,
            "dry_run": dry_run,
            "cookies_count": 0,
            "storage_origins": [],
            "lockerless_ref": {},
            "note": "session storage skipped (--no-store-session)",
        }

    bundle: Dict[str, Any] = {"cookies": [], "cookie_hosts": [], "session_storage": {}, "fallback_panel_url": None}
    if chosen_browser in ("auto", "all", "firefox"):
        bundle = _extract_firefox_session_bundle(safe_url, home=home)

    cookies = list(bundle.get("cookies") or [])
    storage = dict(bundle.get("session_storage") or {})
    storage_origins = sorted(str(k) for k in storage.keys())

    if not cookies and not storage:
        return {
            "stored": False,
            "dry_run": dry_run,
            "cookies_count": 0,
            "storage_origins": [],
            "lockerless_ref": {},
            "note": f"no domain-scoped browser session cookies/sessionStorage found for {urllib.parse.urlparse(safe_url).hostname}",
        }

    ref = {"entry": safe_name, "origin": origin, "field": "session_bundle"}
    if dry_run:
        return {
            "stored": False,
            "dry_run": True,
            "cookies_count": len(cookies),
            "storage_origins": storage_origins,
            "lockerless_ref": ref,
            "note": "dry-run: session bundle prepared in memory and would pipe to lockerless put --value-stdin",
        }

    lockerless_bin = shutil.which("lockerless") or "lockerless"
    runner = subprocess_runner or subprocess.run
    bundle_payload = json.dumps(
        {
            "schema": "cotutorial.tab-session-bundle/v1",
            "target_origin": origin,
            "cookies": cookies,
            "session_storage": storage,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    proc = runner(
        [
            lockerless_bin,
            "put",
            "--name",
            safe_name,
            "--origin",
            origin,
            "--field",
            "session_bundle",
            "--value-stdin",
        ],
        input=bundle_payload,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()
        raise RuntimeError(f"lockerless put failed for {safe_name}: {err[:200]}")

    return {
        "stored": True,
        "dry_run": False,
        "cookies_count": len(cookies),
        "storage_origins": storage_origins,
        "lockerless_ref": ref,
        "note": f"stored {len(cookies)} cookie(s) via stdin in Lockerless entry {safe_name}",
    }


def _resolve_tab_sessions_auth(*, acting_user: str = "") -> Tuple[str, str, str]:
    origin, op_token = _resolve_tellmesh_auth()
    creds = load_credentials() or {}
    actor = acting_user.strip().lower() or str(creds.get("email") or os.environ.get("TELLMESH_ACTING_USER") or "").strip().lower()
    if op_token:
        return origin, op_token, actor
    pa_token = str(creds.get("access_token") or "").strip()
    return origin, pa_token, ""


def tellmesh_tab_sessions_request(
    method: str,
    action: str,
    *,
    body: Optional[Dict[str, Any]] = None,
    query: Optional[Dict[str, str]] = None,
    acting_user: str = "",
    timeout: float = 12.0,
    opener: Any = None,
) -> Tuple[bool, int, Dict[str, Any]]:
    """Send a secret-checked request to TellMesh `/login/tab-sessions-api.php`."""
    origin, token, resolved_actor = _resolve_tab_sessions_auth(acting_user=acting_user)
    if not token:
        return False, 401, {
            "ok": False,
            "code": "tellmesh_token_missing",
            "error": "Brak tokenu TellMesh / PersonAuth (zaloguj się przez `cotutorial login` lub ustaw TELLMESH_DECISION_TOKEN).",
        }
    if body is not None:
        assert_secret_free_payload(body)

    params = {"action": action}
    if query:
        for k, v in query.items():
            if v:
                params[k] = v
    url = f"{origin}/login/tab-sessions-api.php?{urllib.parse.urlencode(params)}"
    headers: Dict[str, str] = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    if method.upper() == "POST":
        headers["X-Tellmesh-Tab-Sessions"] = "1"
    if resolved_actor:
        headers["X-Tellmesh-Acting-User"] = resolved_actor

    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    if raw is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=raw, method=method.upper(), headers=headers)
    url_open = opener or urllib.request.urlopen
    try:
        with url_open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return True, int(getattr(resp, "status", 200)), data if isinstance(data, dict) else {"raw": data}
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8", errors="replace"))
        except Exception:
            err = {"ok": False, "error": f"http_{exc.code}"}
        return False, int(exc.code), err if isinstance(err, dict) else {"ok": False, "error": str(err)}
    except Exception as exc:
        return False, 503, {"ok": False, "code": "tellmesh_unreachable", "error": str(exc)}


def share_browser_tab_session(
    *,
    url: str = "",
    browser: str = "all",
    tab_index: Optional[int] = None,
    title: str = "",
    scope: str,
    allowed_users: Union[str, Sequence[str]],
    access_level: str = "view",
    open_mode: str = "both",
    ttl_s: int = 3600,
    vm: str = "default",
    novnc_url: Optional[str] = None,
    display: Optional[str] = None,
    device_id: str = "",
    lockerless_entry: str = "",
    store_session: bool = True,
    acting_user: str = "",
    dry_run: bool = False,
    home: Optional[Path] = None,
    subprocess_runner: Any = None,
    opener: Any = None,
) -> Dict[str, Any]:
    """One-step share: select tab -> store cookies in Lockerless -> register TellMesh share -> return url.twinerd.com link."""
    scope_uri = normalize_scope_uri(scope)
    users = normalize_allowed_users(allowed_users)

    lvl = (access_level or "view").strip().lower()
    if lvl not in ("view", "interactive"):
        raise ValueError("access_level must be 'view' or 'interactive'.")
    mode = (open_mode or "both").strip().lower()
    if mode not in ("both", "twinerd", "url_twinerd"):
        raise ValueError("open_mode must be 'both', 'twinerd', or 'url_twinerd'.")
    ttl_clamped = max(300, min(86400, int(ttl_s)))

    selected_title = title.strip()
    chosen_browser = (browser or "all").strip().lower()
    if url.strip():
        target_url = sanitize_target_url(url)
    else:
        snap = list_recent_browser_tabs(browser=chosen_browser, home=home, limit=10)
        sel = select_browser_and_tab(snap, browser=chosen_browser, tab_index=tab_index)
        target_url = sanitize_target_url(str(sel["url"]))
        chosen_browser = str(sel.get("browser") or chosen_browser)
        if not selected_title:
            selected_title = str(sel.get("title") or "").strip()

    if not selected_title:
        selected_title = urllib.parse.urlparse(target_url).hostname or "Shared session"
    selected_title = selected_title[:120]

    session_store = store_tab_session_in_lockerless(
        target_url,
        entry_name=lockerless_entry,
        browser=chosen_browser,
        store_session=store_session,
        dry_run=dry_run,
        home=home,
        subprocess_runner=subprocess_runner,
    )

    disp_info = resolve_live_twinerd_display(display=display, novnc_url=novnc_url, vm=vm)
    tw_ref: Dict[str, str] = {"vm_id": (vm or "default").strip()}
    if device_id.strip():
        tw_ref["device_id"] = device_id.strip()
    if disp_info.get("display"):
        tw_ref["display"] = str(disp_info["display"])
    if disp_info.get("novnc_url"):
        tw_ref["novnc_url"] = str(disp_info["novnc_url"])

    create_body: Dict[str, Any] = {
        "title": selected_title,
        "target_url": target_url,
        "scope": scope_uri,
        "allowed_users": users,
        "access_level": lvl,
        "open_mode": mode,
        "ttl_s": ttl_clamped,
        "twinerd_ref": tw_ref,
        "lockerless_ref": session_store.get("lockerless_ref") or {},
    }
    assert_secret_free_payload(create_body)

    origin, _, _ = _resolve_tab_sessions_auth(acting_user=acting_user)
    manage_url = f"{origin}/login/tab-sessions.html"
    if dry_run:
        return {
            "schema": "cotutorial.tab-share/v1",
            "status": "dry_run",
            "target_url": target_url,
            "scope_uri": scope_uri,
            "allowed_users": users,
            "tellmesh_payload": create_body,
            "session_store": session_store,
            "tellmesh_manage_url": manage_url,
        }

    ok, http_status, data = tellmesh_tab_sessions_request(
        "POST",
        "create",
        body=create_body,
        acting_user=acting_user,
        opener=opener,
    )
    if not ok or not isinstance(data.get("item"), dict):
        return {
            "schema": "cotutorial.tab-share/v1",
            "status": "error",
            "http_status": http_status,
            "error": data.get("error") or data.get("code") or "share_create_failed",
            "session_store": session_store,
            "tellmesh_manage_url": manage_url,
        }

    item = data["item"]
    return {
        "schema": "cotutorial.tab-share/v1",
        "status": "shared",
        "http_status": http_status,
        "share_id": item.get("share_id"),
        "url_twinerd": item.get("url_twinerd"),
        "twinerd_portal_url": item.get("twinerd_portal_url"),
        "tellmesh_manage_url": manage_url,
        "item": item,
        "session_store": session_store,
    }


def list_shared_tab_sessions(
    *,
    scope: str = "",
    role: str = "all",
    acting_user: str = "",
    opener: Any = None,
) -> Dict[str, Any]:
    query: Dict[str, str] = {"role": (role or "all").strip()}
    if scope.strip():
        query["scope"] = normalize_scope_uri(scope)
    ok, http_status, data = tellmesh_tab_sessions_request(
        "GET",
        "list",
        query=query,
        acting_user=acting_user,
        opener=opener,
    )
    return {
        "schema": "cotutorial.tab-share-list/v1",
        "status": "ok" if ok else "error",
        "http_status": http_status,
        **data,
    }


def revoke_shared_tab_session(
    share_id: str,
    *,
    acting_user: str = "",
    opener: Any = None,
) -> Dict[str, Any]:
    sid = str(share_id or "").strip()
    if not _SHARE_ID_RE.match(sid):
        raise ValueError(f"Invalid share_id: {share_id!r} (expected tbs_<hex>).")
    ok, http_status, data = tellmesh_tab_sessions_request(
        "POST",
        "revoke",
        body={"share_id": sid},
        acting_user=acting_user,
        opener=opener,
    )
    return {
        "schema": "cotutorial.tab-share-revoke/v1",
        "status": "revoked" if ok else "error",
        "http_status": http_status,
        **data,
    }


def run_lockerless_access(
    args: Sequence[str],
    *,
    subprocess_runner: Any = None,
) -> Dict[str, Any]:
    """Delegate credential discovery & SSH/Vault addressing to `lockerless find`."""
    lockerless_bin = shutil.which("lockerless")
    if not lockerless_bin and subprocess_runner is None:
        return {
            "schema": "cotutorial.access/v1",
            "status": "unavailable",
            "returncode": 127,
            "stdout": "",
            "stderr": "lockerless CLI not found on PATH.",
        }
    runner = subprocess_runner or subprocess.run
    cmd = [lockerless_bin or "lockerless", "find", *list(args)]
    proc = runner(cmd, capture_output=True, text=True, timeout=20, check=False)
    return {
        "schema": "cotutorial.access/v1",
        "status": "ok" if proc.returncode == 0 else "error",
        "returncode": int(proc.returncode),
        "stdout": str(proc.stdout or ""),
        "stderr": str(proc.stderr or ""),
    }
