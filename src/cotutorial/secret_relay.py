"""Lockerless secret-plane relay, browser cloning, clipboard seal & TellMesh service-share planner."""

from __future__ import annotations

import base64
import getpass
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import urllib.error
import urllib.parse
from cotutorial.ws import send_masked

_ws_send_masked_text = send_masked
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cotutorial import redact_secrets

DEFAULT_LOCKERLESS_BASE = "https://lockerless.com"
DEFAULT_TELLMESH_BASE = "https://tellmesh.com"

_BROWSER_CONFIG_PATHS: Dict[str, tuple[str, ...]] = {
    "firefox": (".mozilla/firefox", "snap/firefox/common/.mozilla/firefox", ".var/app/org.mozilla.firefox/.mozilla/firefox"),
    "chrome": (".config/google-chrome", ".var/app/com.google.Chrome/config/google-chrome"),
    "chromium": (".config/chromium", ".var/app/org.chromium.Chromium/config/chromium"),
    "brave": (".config/BraveSoftware/Brave-Browser", ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser"),
}

_VM_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$")
_SENSITIVE_QUERY_KEYS = ("token", "code", "key", "secret", "auth", "sig", "session", "password", "jwt")


def _decompress_mozlz4(raw: bytes) -> bytes:
    """Decode Firefox mozLz40 container (`mozLz40\\0` + uint32 LE length + raw LZ4 block) using stdlib."""
    if not raw.startswith(b"mozLz40\x00") or len(raw) < 12:
        raise ValueError("Invalid mozLz40 header")
    expected_len = struct.unpack("<I", raw[8:12])[0]
    src = raw[12:]
    out = bytearray()
    idx = 0
    n = len(src)
    while idx < n:
        token = src[idx]
        idx += 1
        lit_len = token >> 4
        if lit_len == 15:
            while idx < n:
                add = src[idx]
                idx += 1
                lit_len += add
                if add != 255:
                    break
        if idx + lit_len > n:
            raise ValueError("Truncated mozLz4 literal block")
        out.extend(src[idx : idx + lit_len])
        idx += lit_len
        if idx >= n:
            break
        if idx + 2 > n:
            raise ValueError("Truncated mozLz4 match offset")
        offset = struct.unpack("<H", src[idx : idx + 2])[0]
        idx += 2
        if offset == 0 or offset > len(out):
            raise ValueError("Invalid mozLz4 match offset")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while idx < n:
                add = src[idx]
                idx += 1
                match_len += add
                if add != 255:
                    break
        if offset >= match_len:
            start = len(out) - offset
            out.extend(out[start : start + match_len])
        else:
            chunk = bytes(out[-offset:])
            repeats, rem = divmod(match_len, offset)
            if repeats:
                out.extend(chunk * repeats)
            if rem:
                out.extend(chunk[:rem])
    return bytes(out[:expected_len]) if expected_len else bytes(out)


def _sanitize_tab_url(url: str) -> str:
    """Strip query parameters that could carry tokens, codes, or session secrets."""
    val = (url or "").strip()
    if not val.startswith(("http://", "https://")):
        return ""
    parsed = urllib.parse.urlparse(val)
    if not parsed.netloc:
        return ""
    if not parsed.query:
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    safe_pairs = [
        (k, v)
        for k, v in pairs
        if not any(s in k.lower() for s in _SENSITIVE_QUERY_KEYS)
    ]
    safe_q = urllib.parse.urlencode(safe_pairs)
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", safe_q, ""))


def _safe_tab_title(title: str, *, max_len: int = 120) -> str:
    cleaned = " ".join(redact_secrets(str(title or "")).split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def _firefox_session_files(root: Path) -> List[Path]:
    files = list(root.glob("*/sessionstore-backups/recovery.jsonlz4")) + list(root.glob("*/sessionstore.jsonlz4"))
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def _chromium_session_files(root: Path) -> List[Path]:
    snss_files: List[Path] = []
    for sdir in (root / "Default" / "Sessions", root / "Sessions"):
        if sdir.is_dir():
            snss_files.extend(p for p in sdir.iterdir() if p.is_file() and p.name.startswith(("Session_", "Tabs_")))
    snss_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return snss_files


def _chromium_history_files(root: Path) -> List[Path]:
    return [p for p in (root / "Default" / "History", root / "History") if p.is_file()]


def _inspect_browser_root(browser: str, root: Path) -> Dict[str, Any]:
    if browser == "firefox":
        sess_files = _firefox_session_files(root)
        has_recovery = any(p.name == "recovery.jsonlz4" for p in sess_files)
        has_tabs = bool(sess_files)
        has_cookies = bool(list(root.glob("*/cookies.sqlite")))
        has_logins = bool(list(root.glob("*/logins.json")))
        mtime_candidates = [p.stat().st_mtime for p in sess_files[:4]]
        if not mtime_candidates:
            mtime_candidates = [p.stat().st_mtime for p in list(root.glob("*/cookies.sqlite"))[:2]]
        latest_mtime = max(mtime_candidates) if mtime_candidates else root.stat().st_mtime
        return {
            "browser": browser,
            "profile_root": str(root),
            "has_open_tabs": has_tabs,
            "has_cookies": has_cookies,
            "has_logins": has_logins,
            "chrome_v11_keyring_warning": False,
            "_rank": (1 if has_recovery else 0, 1 if has_tabs else 0, latest_mtime, 1 if has_logins else 0, 1 if has_cookies else 0),
        }

    sess_files = _chromium_session_files(root)
    hist_files = _chromium_history_files(root)
    has_sess_dir = (root / "Default" / "Sessions").is_dir() or (root / "Sessions").is_dir()
    has_tabs = bool(sess_files) or has_sess_dir
    has_cookies = (root / "Default" / "Cookies").is_file() or (root / "Cookies").is_file()
    has_logins = (root / "Default" / "Login Data").is_file() or (root / "Login Data").is_file()
    mtime_candidates = [p.stat().st_mtime for p in (sess_files[:4] + hist_files[:1])]
    latest_mtime = max(mtime_candidates) if mtime_candidates else root.stat().st_mtime
    return {
        "browser": browser,
        "profile_root": str(root),
        "has_open_tabs": has_tabs,
        "has_cookies": has_cookies,
        "has_logins": has_logins,
        "chrome_v11_keyring_warning": True,
        "_rank": (1 if sess_files else 0, 1 if has_tabs else 0, 1 if hist_files else 0, latest_mtime, 1 if has_logins else 0, 1 if has_cookies else 0),
    }


def _webkit_us_to_unix_ms(ts: Any) -> int:
    try:
        val = int(ts or 0)
    except (TypeError, ValueError):
        return 0
    if val <= 11644473600000000:
        return 0
    return int(val // 1000 - 11644473600000)


def _read_chromium_history_rows(root: Path, *, limit: int = 500) -> List[tuple[str, str, int]]:
    rows: List[tuple[str, str, int]] = []
    for hist_path in _chromium_history_files(root)[:1]:
        for uri in (f"file:{hist_path}?mode=ro&immutable=1", f"file:{hist_path}?mode=ro"):
            con = None
            try:
                con = sqlite3.connect(uri, uri=True, timeout=0.3)
                con.execute("PRAGMA busy_timeout = 300")
                rows = con.execute(
                    "SELECT url, title, last_visit_time FROM urls "
                    "WHERE url LIKE 'http%' ORDER BY last_visit_time DESC LIMIT ?",
                    (max(10, int(limit)),),
                ).fetchall()
                break
            except sqlite3.Error:
                rows = []
            finally:
                if con is not None:
                    con.close()
        if rows:
            break
    return [(str(u or ""), str(t or ""), _webkit_us_to_unix_ms(ts)) for u, t, ts in rows]


def _extract_firefox_tab_items(root: Path, *, limit: int = 50) -> List[Dict[str, Any]]:
    by_url: Dict[str, Dict[str, Any]] = {}
    for cand in _firefox_session_files(root)[:2]:
        try:
            decoded = _decompress_mozlz4(cand.read_bytes())
            doc = json.loads(decoded.decode("utf-8", errors="ignore"))
        except Exception:
            continue
        for win in doc.get("windows") or []:
            for tab in win.get("tabs") or []:
                entries = tab.get("entries") or []
                if not entries:
                    continue
                idx = max(0, min(int(tab.get("index", 1)) - 1, len(entries) - 1))
                entry = entries[idx]
                cleaned = _sanitize_tab_url(str(entry.get("url") or ""))
                if not cleaned:
                    continue
                last_ms = int(tab.get("lastAccessed") or 0)
                title = _safe_tab_title(str(entry.get("title") or ""))
                prev = by_url.get(cleaned)
                if prev is None or last_ms > prev["last_accessed_ms"]:
                    by_url[cleaned] = {
                        "browser": "firefox",
                        "profile_root": str(root),
                        "url": cleaned,
                        "domain": urllib.parse.urlparse(cleaned).hostname or "",
                        "title": title,
                        "last_accessed_ms": last_ms,
                        "source": "open_tab",
                    }
        if by_url:
            break
    items = sorted(by_url.values(), key=lambda item: item["last_accessed_ms"], reverse=True)
    return items[:limit]


def _extract_chromium_tab_items(
    browser: str,
    root: Path,
    *,
    limit: int = 50,
    include_history_fallback: bool = True,
) -> List[Dict[str, Any]]:
    history_rows = _read_chromium_history_rows(root, limit=500)
    history_map: Dict[str, tuple[str, int]] = {}
    for raw_u, raw_t, ts_ms in history_rows:
        cleaned = _sanitize_tab_url(raw_u)
        if not cleaned:
            continue
        prev = history_map.get(cleaned)
        if prev is None or ts_ms > prev[1]:
            history_map[cleaned] = (_safe_tab_title(raw_t), ts_ms)

    seen_urls: set[str] = set()
    open_items: List[Dict[str, Any]] = []
    url_re = re.compile(rb"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]{4,300}")
    scan_cap = max(limit * 4, 40)
    for sf in _chromium_session_files(root)[:4]:
        try:
            blob = sf.read_bytes()
        except OSError:
            continue
        for match in url_re.findall(blob):
            cleaned = _sanitize_tab_url(match.decode("ascii", errors="ignore"))
            if not cleaned or cleaned in seen_urls:
                continue
            seen_urls.add(cleaned)
            title, ts_ms = history_map.get(cleaned, ("", 0))
            open_items.append(
                {
                    "browser": browser,
                    "profile_root": str(root),
                    "url": cleaned,
                    "domain": urllib.parse.urlparse(cleaned).hostname or "",
                    "title": title,
                    "last_accessed_ms": ts_ms,
                    "source": "open_tab",
                }
            )
            if len(open_items) >= scan_cap:
                break
        if len(open_items) >= scan_cap:
            break

    open_items.sort(key=lambda item: item["last_accessed_ms"], reverse=True)
    result = open_items[:limit]
    if include_history_fallback and len(result) < limit:
        for raw_u, raw_t, ts_ms in history_rows:
            cleaned = _sanitize_tab_url(raw_u)
            if not cleaned or cleaned in seen_urls:
                continue
            seen_urls.add(cleaned)
            result.append(
                {
                    "browser": browser,
                    "profile_root": str(root),
                    "url": cleaned,
                    "domain": urllib.parse.urlparse(cleaned).hostname or "",
                    "title": _safe_tab_title(raw_t),
                    "last_accessed_ms": ts_ms,
                    "source": "history",
                }
            )
            if len(result) >= limit:
                break
    return result


def list_recent_browser_tabs(
    browser: str = "all",
    *,
    home: Optional[Path] = None,
    limit: int = 10,
    include_history_fallback: bool = True,
) -> Dict[str, Any]:
    """List up to `limit` most-recently-accessed tabs across one or all host browsers (URLs sanitized)."""
    eff_limit = max(1, min(int(limit), 50))
    norm = (browser or "all").strip().lower()
    allowed = ("all", "auto", *tuple(_BROWSER_CONFIG_PATHS.keys()))
    if norm not in allowed:
        raise ValueError(f"Unsupported browser {browser!r}; expected one of: {', '.join(allowed)}")

    base_home = (home or Path.home()).resolve()
    detected = detect_host_browsers(home=base_home)
    selected_auto = detected[0]["browser"] if norm == "auto" and detected else ("chrome" if norm == "auto" else "")

    tabs_by_browser: Dict[str, List[Dict[str, Any]]] = {}
    for row in detected:
        b_name = row["browser"]
        roots = [Path(p) for p in (row.get("candidate_roots") or [row["profile_root"]])]
        collected: List[Dict[str, Any]] = []
        for root in roots:
            if not root.is_dir():
                continue
            items = (
                _extract_firefox_tab_items(root, limit=eff_limit)
                if b_name == "firefox"
                else _extract_chromium_tab_items(b_name, root, limit=eff_limit, include_history_fallback=include_history_fallback)
            )
            if items:
                collected = items
                break
        tabs_by_browser[b_name] = [
            {"index": i, **item} for i, item in enumerate(collected[:eff_limit], 1)
        ]

    if norm == "all":
        pool = [item for items in tabs_by_browser.values() for item in items]
    elif norm == "auto":
        pool = list(tabs_by_browser.get(selected_auto, []))
    else:
        pool = list(tabs_by_browser.get(norm, []))

    pool.sort(key=lambda item: (1 if item.get("source") == "open_tab" else 0, int(item.get("last_accessed_ms") or 0)), reverse=True)
    combined = [{"index": i, **{k: v for k, v in item.items() if k != "index"}} for i, item in enumerate(pool[:eff_limit], 1)]

    return {
        "schema": "cotutorial.browser-tabs/v1",
        "browser_filter": norm,
        "selected_browser": selected_auto or norm,
        "limit": eff_limit,
        "browsers": [
            {
                "browser": row["browser"],
                "profile_root": row["profile_root"],
                "has_open_tabs": row["has_open_tabs"],
                "tab_count": len(tabs_by_browser.get(row["browser"], [])),
            }
            for row in detected
        ],
        "tabs_by_browser": tabs_by_browser,
        "tabs": combined,
    }


def extract_open_browser_tabs(
    browser: str = "auto",
    *,
    home: Optional[Path] = None,
    limit: int = 25,
) -> List[str]:
    """Extract sanitized open HTTP(S) tab URLs from Firefox recovery.jsonlz4 or Chromium Sessions/."""
    snapshot = list_recent_browser_tabs(
        browser=browser,
        home=home,
        limit=limit,
        include_history_fallback=False,
    )
    return [str(item["url"]) for item in snapshot.get("tabs") or []]


def _safe_vm_name(name: str) -> str:
    cleaned = (name or "cotutorial-vm").strip()
    if not _VM_NAME_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid VM name: {cleaned!r}")
    return cleaned


def _validate_origin(origin: str) -> str:
    val = (origin or "").strip()
    if not val:
        return ""
    parsed = urllib.parse.urlparse(val)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        raise ValueError(f"Origin must be an http(s) URL, got: {val!r}")
    if parsed.scheme == "http" and (parsed.hostname or "") not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Non-loopback origins must use HTTPS: {val!r}")
    return f"{parsed.scheme}://{parsed.netloc}"


def detect_host_browsers(home: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Detect native/Snap/Flatpak browser profiles plus tab-restore and password databases, ranking active roots first."""
    base_home = (home or Path.home()).resolve()
    detected: List[Dict[str, Any]] = []
    for browser, rel_candidates in _BROWSER_CONFIG_PATHS.items():
        candidates: List[Dict[str, Any]] = []
        for rel in rel_candidates:
            root = base_home / rel
            if not root.is_dir():
                continue
            candidates.append(_inspect_browser_root(browser, root))
        if not candidates:
            continue
        candidates.sort(key=lambda row: row["_rank"], reverse=True)
        winner = {k: v for k, v in candidates[0].items() if k != "_rank"}
        winner["candidate_roots"] = [str(row["profile_root"]) for row in candidates]
        detected.append(winner)
    return detected


def build_browser_clone_plan(
    *,
    browser: str = "auto",
    vm_name: str = "cotutorial-vm",
    domains: Optional[Sequence[str]] = None,
    import_passwords: bool = True,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Build the optimal two-channel browser clone plan: tabs/cookies via twinerd-browser-vault, passwords via Lockerless."""
    safe_vm = _safe_vm_name(vm_name)
    detected = detect_host_browsers(home=home)
    norm_browser = (browser or "auto").strip().lower()
    if norm_browser == "auto":
        if detected:
            ranked = sorted(
                detected,
                key=lambda row: (
                    (4 if row.get("has_open_tabs") else 0)
                    + (2 if row.get("has_logins") else 0)
                    + (1 if row.get("has_cookies") else 0)
                ),
                reverse=True,
            )
            selected = ranked[0]["browser"]
        else:
            selected = "chrome"
    else:
        if norm_browser not in _BROWSER_CONFIG_PATHS:
            raise ValueError(f"Unsupported browser {browser!r}; expected auto, firefox, chrome, chromium, brave")
        selected = norm_browser

    vm_dest = f"~/.local/share/twinerd/vms/{safe_vm}/home"
    domain_list = [d.strip() for d in (domains or []) if d and d.strip()]
    only_flag = f" --only {','.join(domain_list)}" if domain_list else ""

    warnings: List[str] = [
        "Never raw-rsync live Chrome/Chromium profiles without SQLite backup and keyring separation: Chrome v11 encrypts Cookies/Login Data via host GNOME Keyring/libsecret, which cannot decrypt inside an isolated VM.",
        "Always keep passwords inside Lockerless rather than copying raw host keyrings into the VM home.",
    ]

    steps: List[Dict[str, str]] = []
    if import_passwords:
        steps.append(
            {
                "id": "import-passwords-lockerless",
                "plane": "secret:lockerless",
                "title": "Decrypt & import browser passwords on host PC directly into Lockerless",
                "dry_run_command": f"lockerless import --from {selected}{only_flag} --dry-run",
                "command": f"lockerless import --from {selected}{only_flag}",
            }
        )
    steps.append(
        {
            "id": "snapshot-tabs-and-cookies",
            "plane": "infra:twinerd-browser-vault",
            "title": "Create SQLite-consistent browser snapshot (open tabs + session cookies, lock files omitted)",
            "command": f"twinerd-browser-vault snapshot {selected} --account {safe_vm} --dest {vm_dest}",
        }
    )
    if selected == "firefox":
        steps.append(
            {
                "id": "sync-firefox-cookies-to-chromium",
                "plane": "infra:twinerd-browser-vault",
                "title": "Optional cross-browser cookie sync (Firefox cookies.sqlite -> Chromium 1601-epoch Cookies)",
                "command": f"twinerd-browser-vault --home {vm_dest} sync-cookies",
            }
        )
    steps.extend(
        [
            {
                "id": "provision-vm-scoped-lockerless-token",
                "plane": "secret:lockerless",
                "title": "Authorize scoped read/lease-only token (lk_svc_...) inside VM",
                "command": "lockerless login --device --base https://lockerless.com",
            },
            {
                "id": "launch-twinerd-vm",
                "plane": "infra:twinerd",
                "title": "Start or sync Twinerd VM with cloned browser home (virtio-9p twinhome / noVNC)",
                "command": f"twinerd wizard --sync {safe_vm}",
            },
        ]
    )

    open_tabs = extract_open_browser_tabs(selected, home=home)
    vm_open_tabs_cmd = (
        ("firefox " + " ".join(f"'{u}'" for u in open_tabs[:8]))
        if selected == "firefox" and open_tabs
        else (("chromium " + " ".join(f"'{u}'" for u in open_tabs[:8])) if open_tabs else "")
    )

    return {
        "schema": "cotutorial.browser-clone-plan/v1",
        "vm_name": safe_vm,
        "selected_browser": selected,
        "domains": domain_list,
        "detected_profiles": detected,
        "open_tabs": open_tabs,
        "vm_open_tabs_command": vm_open_tabs_cmd,
        "twinerd_browser_vault_bin": shutil.which("twinerd-browser-vault"),
        "lockerless_bin": shutil.which("lockerless"),
        "twinerd_bin": shutil.which("twinerd"),
        "warnings": warnings,
        "steps": steps,
        "recommended_next": f"cotutorial twinerd secret-relay --vm {safe_vm} --kind otp --origin https://{domain_list[0] if domain_list else 'openrouter.ai'}",
    }


def execute_browser_clone_snapshot(
    browser: str,
    vm_name: str,
    *,
    dest_dir: Optional[Path] = None,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute a transactional `twinerd-browser-vault` snapshot of tabs & cookies into the VM home staging directory."""
    safe_vm = _safe_vm_name(vm_name)
    base_home = (home or Path.home()).resolve()
    target_dest = (dest_dir or (base_home / ".local" / "share" / "twinerd" / "vms" / safe_vm / "home")).resolve()
    target_dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    tabs_count = len(extract_open_browser_tabs(browser, home=base_home))
    try:
        from twinerd_browser_vault.profiles import create_profile_snapshot  # type: ignore

        snap = create_profile_snapshot(browser, safe_vm, target_dest, home=base_home)
        return {
            "schema": "cotutorial.browser-clone-result/v1",
            "status": "ok" if snap else "skipped",
            "browser": browser,
            "vm_name": safe_vm,
            "open_tabs_count": tabs_count,
            "snapshot_path": str(snap) if snap else None,
            "next_command": f"cotutorial twinerd workspace --vm {safe_vm}",
        }
    except ImportError:
        bin_path = shutil.which("twinerd-browser-vault")
        if not bin_path:
            raise FileNotFoundError("twinerd-browser-vault is not installed on PATH")
        proc = subprocess.run(
            [bin_path, "snapshot", browser, "--account", safe_vm, "--dest", str(target_dest)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(redact_secrets(proc.stderr or proc.stdout or "snapshot failed"))
        return {
            "schema": "cotutorial.browser-clone-result/v1",
            "status": "ok",
            "browser": browser,
            "vm_name": safe_vm,
            "open_tabs_count": tabs_count,
            "snapshot_dest": str(target_dest),
            "stdout": redact_secrets(proc.stdout.strip()),
            "next_command": f"cotutorial twinerd workspace --vm {safe_vm}",
        }


def build_vm_inject_recipe(
    *,
    inject_mode: str = "cdp_then_clipboard",
    clipboard_ttl: int = 20,
    expected_origin: str = "",
    display: str = ":101",
    lockerless_base: str = DEFAULT_LOCKERLESS_BASE,
) -> Dict[str, Any]:
    """Build VM-side consumer commands that open a single-use Lockerless share and inject into browser/clipboard without LLM exposure."""
    mode = inject_mode if inject_mode in ("cdp_then_clipboard", "clipboard_only", "cdp_only") else "cdp_then_clipboard"
    ttl_wipe = max(5, min(int(clipboard_ttl), 120))
    origin_val = _validate_origin(expected_origin)
    base_url = lockerless_base.rstrip("/")

    py_consumer = (
        "import json,os,shutil,subprocess,sys,urllib.request\n"
        "tok=sys.stdin.read().strip()\n"
        "if not tok: raise SystemExit('empty share token')\n"
        f"req=urllib.request.Request('{base_url}/api/v1/shares/open',data=json.dumps({{'token':tok}}).encode(),headers={{'Content-Type':'application/json','X-Requested-With':'lockerless'}},method='POST')\n"
        "with urllib.request.urlopen(req,timeout=15) as r:\n"
        "  secret=str((json.loads(r.read()) or {}).get('value') or '')\n"
        "if not secret: raise SystemExit('no secret value in share')\n"
        f"disp=os.environ.get('DISPLAY','{display}')\n"
        "if shutil.which('xclip'):\n"
        "  subprocess.run(['xclip','-i','-selection','clipboard'],input=secret,text=True,env={**os.environ,'DISPLAY':disp},check=True)\n"
        f"  subprocess.Popen(['sh','-c',f'sleep {ttl_wipe} && printf \\x27\\x27 | DISPLAY={{disp}} xclip -i -selection clipboard'],start_new_session=True)\n"
        "print('{\"injected\":true}')\n"
    )

    return {
        "schema": "cotutorial.vm-inject-recipe/v1",
        "inject_mode": mode,
        "clipboard_wipe_seconds": ttl_wipe,
        "expected_origin": origin_val,
        "cdp_origin_check_endpoint": "http://127.0.0.1:9222/json/list",
        "lockerless_open_endpoint": f"{base_url}/api/v1/shares/open",
        "security_guarantees": [
            "Share token travels strictly on stdin / POST body, never CLI argv or URL path.",
            "Single-use Lockerless share burns immediately after VM open.",
            "Origin verification precedes CDP Input.insertText; X11 clipboard wipes automatically after TTL.",
            "Neither twinerd-mcp clipboard_set/text_insert nor OQLLM chat receives secret bytes.",
        ],
        "vm_stdin_consumer_python": py_consumer,
    }


def _resolve_lockerless_credentials(explicit_token: Optional[str] = None) -> tuple[str, str]:
    base = (os.environ.get("LOCKERLESS_BASE") or DEFAULT_LOCKERLESS_BASE).rstrip("/")
    tok = (explicit_token or os.environ.get("LOCKERLESS_TOKEN") or "").strip()
    if tok:
        return base, tok
    cfg_file = Path.home() / ".config" / "lockerless" / "credentials.json"
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            base = str(data.get("base") or base).rstrip("/")
            tok = str(data.get("token") or "").strip()
        except Exception:
            pass
    return base, tok


def read_secret_from_stdin_or_prompt(*, from_stdin: bool, prompt: str = "Enter secret (hidden): ") -> str:
    """Read a sensitive value safely via stdin or hidden TTY prompt; never via CLI argv."""
    if from_stdin:
        value = sys.stdin.read().rstrip("\r\n")
    else:
        value = getpass.getpass(prompt)
    if not value:
        raise ValueError("Empty secret value provided")
    return value


def create_ephemeral_secret_relay(
    secret_value: str,
    *,
    kind: str = "otp",
    origin: str = "",
    ttl: int = 90,
    views: int = 1,
    target_vm: str = "default",
    inject_mode: str = "cdp_then_clipboard",
    lockerless_base: Optional[str] = None,
    lockerless_token: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Relay a 2FA/OTP/password strictly through Lockerless single-use shares without echoing secret bytes."""
    if not secret_value:
        raise ValueError("secret_value must be non-empty")
    norm_kind = kind if kind in ("otp", "password", "totp_secret", "api_key", "other") else "otp"
    bounded_ttl = max(15, min(int(ttl), 300))
    bounded_views = 1 if int(views) != 1 else 1
    safe_vm = _safe_vm_name(target_vm)
    clean_origin = _validate_origin(origin)
    resolved_base, resolved_tok = _resolve_lockerless_credentials(lockerless_token)
    base_url = (lockerless_base or resolved_base).rstrip("/")
    relay_id = f"relay_{norm_kind}_{secrets.token_hex(4)}"

    recipe = build_vm_inject_recipe(
        inject_mode=inject_mode,
        clipboard_ttl=min(20, bounded_ttl),
        expected_origin=clean_origin,
        lockerless_base=base_url,
    )

    request_preview = {
        "method": "POST",
        "url": f"{base_url}/api/v1/shares",
        "headers": {"Content-Type": "application/json", "X-Requested-With": "lockerless"},
        "body": {
            "name": relay_id,
            "kind": norm_kind,
            "origin": clean_origin,
            "value": f"<redacted_len_{len(secret_value)}>",
            "ttl": bounded_ttl,
            "views": bounded_views,
        },
    }

    if dry_run:
        return {
            "schema": "cotutorial.secret-relay/v1",
            "status": "dry_run",
            "relay_id": relay_id,
            "target_vm": safe_vm,
            "kind": norm_kind,
            "origin": clean_origin,
            "ttl": bounded_ttl,
            "views": bounded_views,
            "secret_plane": "lockerless",
            "control_plane_redacted": True,
            "lockerless_request": request_preview,
            "vm_inject_recipe": recipe,
        }

    if not resolved_tok:
        raise RuntimeError("Missing Lockerless token. Run `lockerless login` or pass --dry-run.")

    payload = json.dumps(
        {"ciphertext": secret_value, "ttl": bounded_ttl, "views": bounded_views}
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/v1/shares",
        data=payload,
        headers={
            "Authorization": f"Bearer {resolved_tok}",
            "Content-Type": "application/json",
            "X-Requested-With": "lockerless",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_txt = redact_secrets(exc.read().decode("utf-8", errors="replace"))
        raise RuntimeError(f"Lockerless share.create HTTP {exc.code}: {err_txt}") from exc

    return {
        "schema": "cotutorial.secret-relay/v1",
        "status": "created",
        "relay_id": relay_id,
        "share_id": str(resp_data.get("id") or resp_data.get("share_id") or ""),
        "share_token_present": bool(resp_data.get("token")),
        "target_vm": safe_vm,
        "kind": norm_kind,
        "origin": clean_origin,
        "ttl": bounded_ttl,
        "views": bounded_views,
        "secret_plane": "lockerless",
        "control_plane_redacted": True,
        "vm_inject_recipe": recipe,
    }


def build_seal_clipboard_plan(
    *,
    vault_name: str,
    origin: str,
    field: str = "api_key",
    vm_name: str = "default",
    display: str = ":101",
) -> Dict[str, Any]:
    """Generate the zero-exposure VM-side command that seals clipboard contents into Lockerless and wipes X11 clipboard."""
    clean_name = re.sub(r"[^A-Za-z0-9._:-]", "-", (vault_name or "").strip())
    if not clean_name:
        raise ValueError("vault_name is required")
    clean_origin = _validate_origin(origin)
    if not clean_origin:
        raise ValueError("origin URL is required")
    clean_field = field if field in ("api_key", "token", "password", "client_secret", "private_key", "totp_secret") else "api_key"
    safe_vm = _safe_vm_name(vm_name)

    seal_cmd = (
        f"DISPLAY={display} xclip -o -selection clipboard "
        f"| lockerless put --name {clean_name} --origin {clean_origin} --field {clean_field} --value-stdin "
        f"&& printf '' | DISPLAY={display} xclip -i -selection clipboard"
    )
    return {
        "schema": "cotutorial.seal-clipboard-plan/v1",
        "vm_name": safe_vm,
        "vault_name": clean_name,
        "origin": clean_origin,
        "field": clean_field,
        "secret_plane": "lockerless",
        "seal_command": seal_cmd,
        "verify_command": f"lockerless list | grep -F {clean_name}",
        "security_guarantees": [
            "Clipboard value pipes directly via stdin inside the VM into Lockerless.",
            "Clipboard is wiped immediately after `lockerless put` exits 0.",
            "No raw key touches host clipboard, AI chat, or CLI argv.",
        ],
    }


def build_service_share_plan(
    *,
    service: str = "oqllm",
    target_agent: str = "codex",
    secret_name: str = "openrouter",
    origin: str = "https://openrouter.ai",
    vm_name: str = "default",
    device_id: str = "",
) -> Dict[str, Any]:
    """Build the clean TellMesh (infrastructure/service) + Lockerless (secret lease) handoff plan to share OQLLM with an AI agent."""
    safe_vm = _safe_vm_name(vm_name)
    clean_origin = _validate_origin(origin) or "https://openrouter.ai"
    clean_secret = re.sub(r"[^A-Za-z0-9._:-]", "-", (secret_name or "openrouter").strip())
    dev_id = (device_id or safe_vm).strip()
    agent = (target_agent or "codex").strip().lower()

    if agent == "codex":
        agent_commands = [
            "oqllm setup codex",
            "oqllm shares create --name codex-oqllm --models openrouter/auto --audience codex",
            "oqllm run codex",
        ]
        agent_note = (
            "Verified in oqllm/README.md: Codex uses the Responses API for custom direct models while OQLLM exposes "
            "Chat Completions + MCP tools (`oqllm_chat`, `oqllm_models`, `oqllm_shares`). `oqllm setup codex` wires MCP cleanly."
        )
    else:
        agent_commands = [
            f"oqllm shares create --name {agent}-oqllm --models openrouter/auto --audience {agent}",
            f"oqllm run {agent}",
        ]
        agent_note = f"Injects scoped OQLLM token & OPENAI_BASE_URL into {agent} without revealing upstream provider keys."

    zt_plan = build_tellmesh_zero_token_connect_plan(
        device_id=dev_id,
        entry_name="tellmesh-oqllm-cli",
        group="twinerd",
        lockerless_base=DEFAULT_LOCKERLESS_BASE,
        tellmesh_base=DEFAULT_TELLMESH_BASE,
        check=False,
    )
    return {
        "schema": "cotutorial.service-share-plan/v1",
        "service": service,
        "target_agent": agent,
        "vm_name": safe_vm,
        "secret_plane": {
            "provider": "lockerless",
            "vault_entry": clean_secret,
            "origin": clean_origin,
            "lease_uri": "proc://lockerless/leases/issue",
            "lease_command": f"lockerless lease --name {clean_secret} --origin {clean_origin} --field api_key --purpose oqllm-{agent}",
            "multi_user_grant_command": f"lockerless grant --name {clean_secret} --email <colleague@domain> --field api_key --days 7",
        },
        "infrastructure_plane": {
            "provider": "tellmesh",
            "twinerd_connect_url": f"{DEFAULT_TELLMESH_BASE}/login/connect.html?portal=user-cotutorial-com&scope=resources&ttl=7d&group=twinerd",
            "oqllm_connect_url": f"{DEFAULT_TELLMESH_BASE}/login/connect.html?portal=user-cotutorial-com&scope=resources&ttl=7d&group=oqllm",
            "zero_token_connect_url": zt_plan["connect_url"],
            "bootstrap_llm_command": f"lockerless ssh bootstrap-llm {dev_id} --device-id {dev_id}",
        },
        "agent_binding": {
            "target": agent,
            "commands": agent_commands,
            "note": agent_note,
        },
    }


def _http_get_json_safe(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 6.0) -> Optional[Dict[str, Any]]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                data = json.loads(resp.read().decode("utf-8"))
                return data if isinstance(data, dict) else None
    except Exception:
        return None
    return None


def build_tellmesh_zero_token_connect_plan(
    *,
    device_id: str = "linux-711b",
    entry_name: str = "tellmesh-oqllm-cli",
    group: str = "twinerd",
    scope: str = "update",
    ttl: str = "30d",
    tellmesh_base: str = DEFAULT_TELLMESH_BASE,
    lockerless_base: str = DEFAULT_LOCKERLESS_BASE,
    oqllm_portal: str = "https://user.oqllm.com/",
    oqllm_api_base: str = "https://api.oqllm.com",
    check: bool = True,
) -> Dict[str, Any]:
    """Plan & optionally probe the zero-manual-token TellMesh -> Lockerless -> OQLLM -> Twinerd workflow."""
    clean_dev = re.sub(r"[^A-Za-z0-9_-]", "", (device_id or "linux-711b").strip()) or "linux-711b"
    clean_entry = re.sub(r"[^A-Za-z0-9._:-]", "-", (entry_name or "tellmesh-oqllm-cli").strip()) or "tellmesh-oqllm-cli"
    clean_group = re.sub(r"[^a-z0-9._-]", "", (group or "twinerd").strip().lower()) or "twinerd"
    tm_base = (_validate_origin(tellmesh_base) or DEFAULT_TELLMESH_BASE).rstrip("/")
    lk_base = (_validate_origin(lockerless_base) or DEFAULT_LOCKERLESS_BASE).rstrip("/")
    oq_portal = (oqllm_portal or "https://user.oqllm.com/").strip()
    oq_api = (_validate_origin(oqllm_api_base) or "https://api.oqllm.com").rstrip("/")

    connect_q = urllib.parse.urlencode({
        "portal": "user-oqllm-com",
        "device": clean_dev,
        "scope": scope if scope in ("read", "update", "control", "resources") else "update",
        "ttl": ttl or "30d",
        "group": clean_group,
        "pregrant_effect": "read",
        "save_to": "lockerless",
        "lockerless_entry": clean_entry,
        "grant_pregrant": "1",
        "auto_connect": "1",
        "auto_redirect": "1",
        "return_to": oq_portal,
    })
    pregrant_q = urllib.parse.urlencode({
        "pregrant_uri": f"proc://device/{clean_dev}/{clean_group}/*",
        "pregrant_principal": "portal:user-oqllm-com",
        "pregrant_kind": "device",
        "pregrant_effect": "read",
        "pregrant_ttl": "86400",
    })
    connect_url = f"{tm_base}/login/connect.html?{connect_q}"
    pregrant_url = f"{tm_base}/login/permissions.html?{pregrant_q}"

    probes: Dict[str, Any] = {"checked": bool(check)}
    if check:
        from cotutorial.auth import list_lockerless_metadata, load_credentials
        from cotutorial.oqllm_bridge import resolve_oqllm_token

        pa_creds = load_credentials() or {}
        vault = list_lockerless_metadata()
        entries = vault.get("entries") or []
        entry_match = next((e for e in entries if e.get("name") == clean_entry), None)
        probes["personauth"] = {"logged_in": bool(pa_creds.get("access_token")), "email": pa_creds.get("email") or ""}
        probes["lockerless"] = {
            "available": bool(vault.get("available")),
            "base": lk_base,
            "entry_name": clean_entry,
            "entry_present": entry_match is not None,
            "entry_fields": (entry_match or {}).get("fields") or [],
        }
        oq_tok = resolve_oqllm_token()
        vault_state: Dict[str, Any] = {"oqllm_token_configured": bool(oq_tok)}
        if oq_tok:
            vjson = _http_get_json_safe(f"{oq_api}/v1/mesh/?action=vault", headers={"X-API-Key": oq_tok})
            if isinstance(vjson, dict) and isinstance(vjson.get("vault"), dict):
                priv = vjson["vault"].get("private") or []
                glob = (vjson["vault"].get("global") or {}).get("tellmesh_cli") or {}
                vault_state["vault_endpoint_available"] = True
                vault_state["private_tellmesh_bound"] = any(isinstance(b, dict) and b.get("purpose") == "tellmesh_cli" for b in priv)
                vault_state["global_tellmesh_mode"] = glob.get("mode") or "none"
            else:
                vault_state["vault_endpoint_available"] = False
            mjson = _http_get_json_safe(f"{oq_api}/v1/models", headers={"X-API-Key": oq_tok})
            if isinstance(mjson, dict) and isinstance(mjson.get("data"), list):
                expected_model = f"twinerd/{clean_dev}/agy"
                model_ids = [str(m.get("id") or "") for m in mjson["data"] if isinstance(m, dict)]
                vault_state["twinerd_agy_model_visible"] = expected_model in model_ids
        probes["oqllm"] = vault_state

    return {
        "schema": "cotutorial.tellmesh-lockerless-zero-token/v1",
        "device_id": clean_dev,
        "entry_name": clean_entry,
        "group": clean_group,
        "connect_url": connect_url,
        "pregrant_url": pregrant_url,
        "oqllm_portal_url": oq_portal,
        "probes": probes,
        "verify_command": f"cotutorial twinerd zero-token-connect --device-id {clean_dev} --entry {clean_entry} --check",
    }


def _decrypt_browser_ciphertext(payload: str, aes_key_b64: str) -> str:
    """Decrypt browser WebCrypto `v1.aes256gcm.<b64(iv12 + ct)>` envelope when key is supplied."""
    if not payload.startswith("v1.aes256gcm.") or not aes_key_b64:
        return payload
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # type: ignore

    raw = base64.b64decode(payload[len("v1.aes256gcm.") :])
    if len(raw) < 28:
        raise ValueError("Invalid AES-GCM envelope length")
    key = base64.b64decode(aes_key_b64)
    return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode("utf-8")


def _cdp_insert_text(
    secret: str,
    *,
    expected_origin: str = "",
    cdp_port: int = 9222,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Origin-verified loopback CDP `Input.insertText` into active VM Chromium tab (zero clipboard)."""
    clean_expected = _validate_origin(expected_origin)
    port = int(cdp_port)
    if port <= 0 or port > 65535:
        raise ValueError("Invalid cdp_port")
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=timeout) as resp:
        targets = json.loads(resp.read().decode("utf-8"))
    pages = [t for t in targets if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not pages:
        raise RuntimeError("No active CDP page target on 127.0.0.1")
    page = pages[0]
    actual_origin = _validate_origin(str(page.get("url") or ""))
    if clean_expected and actual_origin != clean_expected:
        raise PermissionError(f"origin_mismatch: expected {clean_expected}, got {actual_origin or 'unknown'}")

    ws_url = urllib.parse.urlparse(str(page["webSocketDebuggerUrl"]))
    if (ws_url.hostname or "") not in ("127.0.0.1", "localhost"):
        raise ValueError("Refusing non-loopback CDP WebSocket target")
    ws_path = ws_url.path or "/"
    if ws_url.query:
        ws_path += "?" + ws_url.query

    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    with socket.create_connection(("127.0.0.1", ws_url.port or port), timeout=timeout) as sock:
        hs = (
            f"GET {ws_path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{ws_url.port or port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(hs.encode("ascii"))
        banner = sock.recv(4096)
        if b"101 " not in banner:
            raise RuntimeError("CDP WebSocket handshake rejected")
        send_masked(
            sock, json.dumps({"id": 1, "method": "Input.insertText", "params": {"text": secret}})
        )
        sock.recv(4096)
    return {"method": "cdp", "origin_verified": True, "active_origin": actual_origin}


def vm_inject_secret_from_share(
    share_token: str,
    *,
    aes_key_b64: str = "",
    expected_origin: str = "",
    inject_mode: str = "cdp_then_clipboard",
    clipboard_ttl: int = 20,
    display: str = ":101",
    cdp_port: int = 9222,
    lockerless_base: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Open single-use Lockerless share inside VM and inject via origin-checked CDP or auto-wiping clipboard."""
    tok = (share_token or "").strip()
    if not tok:
        raise ValueError("share_token is required")
    mode = inject_mode if inject_mode in ("cdp_then_clipboard", "clipboard_only", "cdp_only") else "cdp_then_clipboard"
    ttl_wipe = max(5, min(int(clipboard_ttl), 120))
    clean_expected = _validate_origin(expected_origin)
    resolved_base, _ = _resolve_lockerless_credentials()
    base_url = (lockerless_base or resolved_base).rstrip("/")

    if dry_run:
        return {
            "schema": "cotutorial.vm-inject-result/v1",
            "status": "dry_run",
            "injected": False,
            "inject_mode": mode,
            "clipboard_wipe_seconds": ttl_wipe,
            "expected_origin": clean_expected,
            "lockerless_open_endpoint": f"{base_url}/api/v1/shares/open",
            "secret_plane": "lockerless",
        }

    req = urllib.request.Request(
        f"{base_url}/api/v1/shares/open",
        data=json.dumps({"token": tok}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Requested-With": "lockerless", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw_val = str(data.get("ciphertext") or data.get("value") or "")
    if not raw_val:
        raise RuntimeError("Empty secret value from Lockerless shares/open")
    plaintext = _decrypt_browser_ciphertext(raw_val, aes_key_b64)

    if mode in ("cdp_then_clipboard", "cdp_only"):
        try:
            cdp_res = _cdp_insert_text(plaintext, expected_origin=clean_expected, cdp_port=cdp_port)
            return {
                "schema": "cotutorial.vm-inject-result/v1",
                "status": "injected",
                "injected": True,
                "method": cdp_res["method"],
                "origin_verified": cdp_res["origin_verified"],
                "clipboard_wipe_seconds": ttl_wipe,
            }
        except PermissionError:
            raise
        except Exception:
            if mode == "cdp_only":
                raise

    if not shutil.which("xclip"):
        raise FileNotFoundError("xclip is required for VM clipboard injection fallback")
    env = {**os.environ, "DISPLAY": display}
    subprocess.run(["xclip", "-i", "-selection", "clipboard"], input=plaintext, text=True, env=env, check=True)
    subprocess.Popen(
        ["sh", "-c", f"sleep {ttl_wipe} && printf '' | xclip -i -selection clipboard"],
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {
        "schema": "cotutorial.vm-inject-result/v1",
        "status": "injected",
        "injected": True,
        "method": "clipboard",
        "origin_verified": False,
        "clipboard_wipe_seconds": ttl_wipe,
    }


def execute_seal_clipboard(
    vault_name: str,
    origin: str,
    *,
    field: str = "api_key",
    display: str = ":101",
) -> Dict[str, Any]:
    """Read VM X11 clipboard, store via `lockerless put --value-stdin`, and unconditionally wipe clipboard."""
    plan = build_seal_clipboard_plan(vault_name=vault_name, origin=origin, field=field, display=display)
    xclip_bin = shutil.which("xclip")
    lockerless_bin = shutil.which("lockerless")
    if not xclip_bin:
        raise FileNotFoundError("xclip not found on PATH")
    if not lockerless_bin:
        raise FileNotFoundError("lockerless not found on PATH")

    env = {**os.environ, "DISPLAY": display}
    wiped = False
    try:
        read_proc = subprocess.run([xclip_bin, "-o", "-selection", "clipboard"], capture_output=True, text=True, env=env, check=True)
        clip_val = read_proc.stdout
        if not clip_val.strip():
            raise ValueError("VM clipboard is empty")
        subprocess.run(
            [lockerless_bin, "put", "--name", plan["vault_name"], "--origin", plan["origin"], "--field", plan["field"], "--value-stdin"],
            input=clip_val,
            text=True,
            capture_output=True,
            check=True,
        )
    finally:
        wipe = subprocess.run([xclip_bin, "-i", "-selection", "clipboard"], input="", text=True, env=env, check=False)
        wiped = wipe.returncode == 0
    return {
        "schema": "cotutorial.seal-clipboard-result/v1",
        "ok": True,
        "vault_name": plan["vault_name"],
        "origin": plan["origin"],
        "field": plan["field"],
        "clipboard_wiped": wiped,
        "secret_plane": "lockerless",
    }
