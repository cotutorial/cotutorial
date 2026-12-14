"""Interactive and programmatic multi-browser + top-10 recent tabs picker for Twinerd & TellMesh."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shlex
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from cotutorial.secret_relay import (
    _decompress_mozlz4,
    _firefox_session_files,
    _sanitize_tab_url,
    build_browser_clone_plan,
    detect_host_browsers,
    execute_browser_clone_snapshot,
    list_recent_browser_tabs,
)
from cotutorial.twinerd_bridge import discover_twinerd_targets
from cotutorial.ws import send_masked

TELLMESH_TWINERD_CONNECT_URL = (
    "https://tellmesh.com/login/connect.html?portal=user-cotutorial-com&scope=resources&ttl=7d&group=twinerd"
)


def validate_open_tab_url(url: str) -> str:
    """Validate that a selected tab URL is an HTTP(S) URL with a non-empty host."""
    cleaned = str(url or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Tab URL must be http(s) with a valid host, got: {url!r}")
    return cleaned


def _tabs_for_browser(snapshot: Dict[str, Any], browser: str) -> List[Dict[str, Any]]:
    norm = (browser or "all").strip().lower()
    if norm == "all":
        return list(snapshot.get("tabs") or [])
    if norm == "auto":
        sel = str(snapshot.get("selected_browser") or "").strip().lower()
        if sel and sel in (snapshot.get("tabs_by_browser") or {}):
            return list((snapshot.get("tabs_by_browser") or {}).get(sel) or [])
        return list(snapshot.get("tabs") or [])
    by_browser = snapshot.get("tabs_by_browser") or {}
    if norm in by_browser:
        return list(by_browser[norm] or [])
    return [t for t in (snapshot.get("tabs") or []) if str(t.get("browser") or "").lower() == norm]


def format_browser_tab_menu(snapshot: Dict[str, Any], *, browser: Optional[str] = None) -> str:
    """Render a concise numbered summary of detected browsers and recent tabs."""
    lines: List[str] = []
    browsers = snapshot.get("browsers") or []
    if browsers:
        summary = ", ".join(f"{b['browser']} ({b.get('tab_count', 0)})" for b in browsers)
        lines.append(f"Browsers: {summary}")
    tabs = _tabs_for_browser(snapshot, browser or str(snapshot.get("browser_filter") or "all"))
    if not tabs:
        lines.append("No recent HTTP(S) tabs detected.")
        return "\n".join(lines)
    lines.append(f"Recent tabs ({len(tabs)}):")
    for idx, tab in enumerate(tabs, 1):
        title = str(tab.get("title") or "").strip()
        label = f"{title} — {tab['url']}" if title else str(tab["url"])
        src = "history" if tab.get("source") == "history" else "open"
        lines.append(f"  {idx:2d}. [{tab['browser']}/{src}] {label}")
    return "\n".join(lines)


def select_browser_and_tab(
    snapshot: Dict[str, Any],
    *,
    browser: Optional[str] = None,
    tab_index: Optional[int] = None,
    url: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve the chosen browser and 1-based tab entry (or explicit HTTP(S) URL)."""
    browsers = snapshot.get("browsers") or []
    known = {str(b["browser"]).lower() for b in browsers}
    chosen_browser = (browser or snapshot.get("browser_filter") or "all").strip().lower() or "all"
    if chosen_browser not in ("all", "auto") and known and chosen_browser not in known:
        raise ValueError(f"Browser {chosen_browser!r} was not detected; available: {', '.join(sorted(known))}")

    if url is not None and str(url).strip():
        safe_url = validate_open_tab_url(url)
        domain = urllib.parse.urlparse(safe_url).hostname or ""
        return {
            "browser": chosen_browser,
            "url": safe_url,
            "domain": domain,
            "title": "",
            "index": None,
            "source": "explicit_url",
        }

    tabs = _tabs_for_browser(snapshot, chosen_browser)
    if not tabs:
        raise ValueError(f"No tabs available for browser {chosen_browser!r}.")
    idx = 1 if tab_index is None else int(tab_index)
    if idx < 1 or idx > len(tabs):
        raise ValueError(f"Tab index {idx} out of range (1..{len(tabs)}).")
    chosen = tabs[idx - 1]
    safe_url = validate_open_tab_url(str(chosen.get("url") or ""))
    return {
        "browser": str(chosen.get("browser") or chosen_browser),
        "url": safe_url,
        "domain": str(chosen.get("domain") or urllib.parse.urlparse(safe_url).hostname or ""),
        "title": str(chosen.get("title") or ""),
        "index": idx,
        "source": str(chosen.get("source") or "open_tab"),
    }


def interactive_pick_browser_and_tab(
    *,
    home: Optional[Path] = None,
    limit: int = 10,
    browser: Optional[str] = None,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], Any] = print,
) -> Dict[str, Any]:
    """Prompt the user to pick a browser and one of up to `limit` most-recent tabs."""
    snapshot = list_recent_browser_tabs(browser="all", home=home, limit=limit)
    browsers_with_tabs = [b for b in (snapshot.get("browsers") or []) if int(b.get("tab_count") or 0) > 0]
    chosen_browser = (browser or "").strip().lower()

    if not chosen_browser:
        if len(browsers_with_tabs) > 1:
            output_fn("Wybierz przeglądarkę:")
            output_fn(f"  0. all (top {snapshot['limit']} ze wszystkich)")
            for i, row in enumerate(browsers_with_tabs, 1):
                output_fn(f"  {i}. {row['browser']} ({row['tab_count']} zakładek)")
            raw_b = input_fn("Przeglądarka [0]: ").strip().lower()
            if not raw_b or raw_b in ("0", "all"):
                chosen_browser = "all"
            elif raw_b.isdigit():
                pos = int(raw_b)
                if pos < 1 or pos > len(browsers_with_tabs):
                    raise ValueError(f"Browser choice {pos} out of range (0..{len(browsers_with_tabs)}).")
                chosen_browser = str(browsers_with_tabs[pos - 1]["browser"])
            else:
                chosen_browser = raw_b
        elif len(browsers_with_tabs) == 1:
            chosen_browser = str(browsers_with_tabs[0]["browser"])
        else:
            chosen_browser = "all"

    tabs = _tabs_for_browser(snapshot, chosen_browser)
    if not tabs:
        raise ValueError(f"No tabs available for browser {chosen_browser!r}.")

    output_fn(format_browser_tab_menu(snapshot, browser=chosen_browser))
    raw_t = input_fn(f"Wybierz zakładkę [1-{len(tabs)}, Enter=1]: ").strip()
    tab_idx = 1 if not raw_t else int(raw_t)
    return select_browser_and_tab(snapshot, browser=chosen_browser, tab_index=tab_idx)


_XVN_DISPLAY_RE = re.compile(r"\b(?:Xtigervnc|Xvnc)\s+(:\d+)\b")
_RFB_PORT_RE = re.compile(r"-rfbport(?:=|\s+)(\d+)")
_GEOMETRY_RE = re.compile(r"-geometry(?:=|\s+)(\d+x\d+)")
_BRIDGE_RE = re.compile(r"twinerd-bridge.*?--listen\s+(?:127\.0\.0\.1:)?(\d+)\s+--target\s+(?:127\.0\.0\.1:)?(\d+)")
_WEBSOCKIFY_RE = re.compile(r"websockify.*?--web\s+\S+\s+(\d+)\s+(?:127\.0\.0\.1:)?(\d+)")
_PREFERRED_NOVNC_WS_PORTS = {6098: 0, 32869: 1, 52373: 2}


def discover_live_novnc_displays(ps_output: Optional[str] = None) -> List[Dict[str, Any]]:
    """Map running Xtigervnc/Xvnc displays to live twinerd-bridge/websockify noVNC ports."""
    if ps_output is None:
        try:
            ps_output = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True, timeout=5, check=False).stdout
        except (OSError, subprocess.SubprocessError):
            ps_output = ""

    vnc_by_rfb: Dict[int, Dict[str, Any]] = {}
    bridges_by_rfb: Dict[int, int] = {}
    for raw_line in (ps_output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_vnc = _XVN_DISPLAY_RE.search(line)
        if m_vnc:
            m_rfb = _RFB_PORT_RE.search(line)
            if m_rfb:
                rfb_port = int(m_rfb.group(1))
                m_geo = _GEOMETRY_RE.search(line)
                vnc_by_rfb[rfb_port] = {
                    "display": m_vnc.group(1),
                    "rfb_port": rfb_port,
                    "geometry": m_geo.group(1) if m_geo else "1024x768",
                }
            continue
        m_br = _BRIDGE_RE.search(line) or _WEBSOCKIFY_RE.search(line)
        if m_br:
            bridges_by_rfb[int(m_br.group(2))] = int(m_br.group(1))

    entries: List[Dict[str, Any]] = []
    seen_displays: set[str] = set()
    for rfb_port, info in vnc_by_rfb.items():
        ws_port = bridges_by_rfb.get(rfb_port)
        if ws_port is None or info["display"] in seen_displays:
            continue
        seen_displays.add(info["display"])
        entries.append(
            {
                "display": info["display"],
                "ws_port": ws_port,
                "rfb_port": rfb_port,
                "geometry": info["geometry"],
                "novnc_url": f"http://127.0.0.1:{ws_port}/vnc.html?autoconnect=true&resize=scale",
            }
        )

    def _rank(item: Dict[str, Any]) -> tuple[int, int]:
        ws = int(item["ws_port"])
        disp_num = int(str(item["display"]).lstrip(":") or "9999")
        pref = _PREFERRED_NOVNC_WS_PORTS.get(ws, 10 + (0 if disp_num < 120 else 1000))
        return (pref, disp_num)

    entries.sort(key=_rank)
    return entries


def _resolve_novnc_relay_url(ws_port: Optional[int], *, target_id: str = "default", display: str = "") -> Optional[str]:
    if not ws_port or int(ws_port) <= 0:
        return None
    explicit = (os.environ.get("TWINERD_NOVNC_RELAY_URL") or "").strip()
    base = (os.environ.get("TWINERD_NOVNC_RELAY_BASE") or "").strip().rstrip("/")
    if not explicit and not base:
        relay_file = Path.home() / ".config" / "twinerd" / "relay.json"
        if relay_file.is_file():
            try:
                cfg = json.loads(relay_file.read_text(encoding="utf-8"))
                if isinstance(cfg, dict):
                    explicit = str(cfg.get("relay_url") or cfg.get("novnc_relay_url") or "").strip()
                    base = str(cfg.get("relay_base") or cfg.get("base_url") or "").strip().rstrip("/")
            except (OSError, ValueError):
                pass
    subs = {
        "ws_port": str(int(ws_port)),
        "target_id": urllib.parse.quote(str(target_id or "default"), safe="-_."),
        "display_num": urllib.parse.quote(str(display or "").lstrip(":"), safe=""),
    }
    raw = ""
    if explicit:
        raw = explicit.format(**subs) if "{" in explicit else explicit
    elif base:
        if "{" in base:
            raw = base.format(**subs)
        else:
            p = int(ws_port)
            raw = f"{base}/_novnc/{p}/vnc.html?autoconnect=true&resize=scale&path=_novnc/{p}/websockify"
    if not raw:
        return None
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower().strip("[]")
    if parsed.scheme.lower() != "https" or not host or host in ("127.0.0.1", "localhost", "::1", "0.0.0.0") or host.endswith(".localhost"):
        return None
    return raw


def _read_unified_default_target() -> Optional[Dict[str, Any]]:
    import tempfile

    override = (os.environ.get("TWINERD_SESSION_REGISTRY_DIR") or "").strip()
    reg_dir = Path(override) if override else (Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "twinerd-sessions")
    reg_path = reg_dir / "targets.json"
    try:
        if not reg_path.is_file():
            return None
        doc = json.loads(reg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    targets = doc.get("targets") if isinstance(doc, dict) else None
    if not isinstance(targets, dict) or not isinstance(targets.get("default"), dict):
        return None
    entry = dict(targets["default"])
    ws_port = int(entry.get("ws_port") or 0)
    if ws_port > 0:
        try:
            with socket.create_connection(("127.0.0.1", ws_port), timeout=0.2):
                pass
        except OSError:
            return None
    return entry


def resolve_live_twinerd_display(
    *,
    display: Optional[str] = None,
    novnc_url: Optional[str] = None,
    vm: str = "default",
    ps_output: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve the active Twinerd X11 display and noVNC URL without spawning throwaway VMs."""
    live = discover_live_novnc_displays(ps_output=ps_output)
    clean_url = (novnc_url or "").strip() or None
    clean_display = (display or "").strip() or None

    if clean_url:
        parsed_port = urllib.parse.urlparse(clean_url).port
        if parsed_port is not None:
            for item in live:
                if int(item["ws_port"]) == int(parsed_port):
                    relay = _resolve_novnc_relay_url(item.get("ws_port"), target_id=vm, display=item["display"])
                    return {**item, "novnc_url": clean_url, "novnc_relay_url": relay}

    if clean_display:
        for item in live:
            if item["display"] == clean_display:
                relay = _resolve_novnc_relay_url(item.get("ws_port"), target_id=vm, display=item["display"])
                return {**item, "novnc_url": clean_url or item["novnc_url"], "novnc_relay_url": relay}
        return {"display": clean_display, "ws_port": None, "rfb_port": None, "geometry": "1024x768", "novnc_url": clean_url, "novnc_relay_url": None}

    if vm == "default":
        reg_default = _read_unified_default_target()
        if reg_default:
            ws_p = int(reg_default.get("ws_port") or 0) or None
            disp = str(reg_default.get("display") or ":100")
            relay = str(reg_default.get("novnc_relay_url") or "") or _resolve_novnc_relay_url(ws_p, target_id=vm, display=disp)
            return {
                "display": disp,
                "ws_port": ws_p,
                "rfb_port": reg_default.get("rfb_port"),
                "geometry": f"{reg_default.get('width', 1024)}x{reg_default.get('height', 768)}",
                "novnc_url": reg_default.get("novnc_url") or (f"http://127.0.0.1:{ws_p}/vnc.html?autoconnect=true&resize=scale" if ws_p else None),
                "novnc_relay_url": relay,
            }

    if live:
        top = dict(live[0])
        top["novnc_relay_url"] = _resolve_novnc_relay_url(top.get("ws_port"), target_id=vm, display=top["display"])
        return top

    targets = discover_twinerd_targets().get("targets") or []
    for t in targets:
        if t.get("target_id") == vm or t.get("display"):
            ws_p = urllib.parse.urlparse(str(t.get("novnc_url") or "")).port
            disp = str(t.get("display") or ":100")
            relay = str(t.get("novnc_relay_url") or "") or _resolve_novnc_relay_url(ws_p, target_id=vm, display=disp)
            return {
                "display": disp,
                "ws_port": ws_p,
                "rfb_port": None,
                "geometry": str(t.get("resolution") or "1024x768"),
                "novnc_url": str(t.get("novnc_url") or "") or None,
                "novnc_relay_url": relay,
            }
    return {"display": ":100", "ws_port": None, "rfb_port": None, "geometry": "1024x768", "novnc_url": clean_url, "novnc_relay_url": None}


def _build_x11_chrome_env(display: str) -> Dict[str, str]:
    """Build subprocess env bound strictly to the target X11 display without Wayland/Xauthority leaks."""
    env = dict(os.environ)
    env["DISPLAY"] = display
    env["XDG_SESSION_TYPE"] = "x11"
    for key in ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XAUTHORITY"):
        env.pop(key, None)
    return env


def _resolve_chrome_bin() -> str:
    for cand in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(cand)
        if found:
            return found
    return "/usr/bin/google-chrome"


def _find_free_loopback_port(start_port: int, *, span: int = 20) -> int:
    for candidate in range(int(start_port), int(start_port) + span):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", candidate)) != 0:
                return candidate
    return int(start_port)


def _cdp_answers(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version", timeout=0.4) as resp:
            return int(getattr(resp, "status", 200)) == 200
    except Exception:
        return False


def _live_profile_cdp_port(profile_dir: Path) -> Optional[int]:
    """Return the active CDP port owned by `profile_dir` iff SingletonLock + DevToolsActivePort + HTTP probe match."""
    if not os.path.lexists(profile_dir / "SingletonLock"):
        return None
    active_file = profile_dir / "DevToolsActivePort"
    if not active_file.is_file():
        return None
    try:
        first_line = active_file.read_text(encoding="utf-8", errors="ignore").splitlines()[0].strip()
        port_val = int(first_line)
    except (OSError, IndexError, ValueError):
        return None
    return port_val if _cdp_answers(port_val) else None


def _launch_chrome_on_x11_display(
    *,
    url: str,
    display: str,
    profile_dir: Path,
    cdp_port: int = 9224,
    geometry: str = "1024x768",
    execute: bool = False,
) -> Dict[str, Any]:
    """Plan or launch X11 Chrome directly inside the Twinerd Xtigervnc display."""
    m_geo = re.fullmatch(r"(\d+)x(\d+)", str(geometry or "1024x768"))
    width, height = (m_geo.group(1), m_geo.group(2)) if m_geo else ("1024", "768")
    chrome_bin = _resolve_chrome_bin()
    eff_port = int(cdp_port)

    def _build_argv(port_val: int) -> List[str]:
        return [
            chrome_bin,
            "--ozone-platform=x11",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-position=0,0",
            f"--window-size={width},{height}",
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={int(port_val)}",
            "--remote-debugging-address=127.0.0.1",
            "--new-window",
            url,
        ]

    if not execute:
        return {
            "schema": "cotutorial.vm-browser-cdp/v1",
            "status": "planned",
            "display": display,
            "cdp_port": eff_port,
            "cdp_url": f"http://127.0.0.1:{eff_port}",
            "profile_dir": str(profile_dir),
            "command": shlex.join(_build_argv(eff_port)),
            "requested_url": url,
        }

    # Reuse already-live Chrome owning this display profile by opening a new tab.
    owned_port = _live_profile_cdp_port(profile_dir)
    if owned_port is not None:
        eff_port = owned_port
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{eff_port}/json/new?{urllib.parse.quote(url, safe='')}",
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if int(getattr(resp, "status", 200)) == 200:
                    return {
                        "schema": "cotutorial.vm-browser-cdp/v1",
                        "status": "ready",
                        "launched_via": "cdp_new_tab",
                        "display": display,
                        "cdp_port": eff_port,
                        "cdp_url": f"http://127.0.0.1:{eff_port}",
                        "profile_dir": str(profile_dir),
                        "command": f"PUT http://127.0.0.1:{eff_port}/json/new",
                        "requested_url": url,
                    }
        except Exception:
            pass

    if _cdp_answers(eff_port):
        eff_port = _find_free_loopback_port(eff_port + 1)

    profile_dir.mkdir(parents=True, exist_ok=True)
    for lock_name in ("SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort"):
        try:
            (profile_dir / lock_name).unlink(missing_ok=True)
        except OSError:
            pass

    argv = _build_argv(eff_port)
    subprocess.Popen(
        argv,
        env=_build_x11_chrome_env(display),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    ready = False
    deadline = time.time() + 5.0
    origin = f"{urllib.parse.urlparse(url).scheme}://{urllib.parse.urlparse(url).netloc}"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{eff_port}/json/list", timeout=0.6) as resp:
                targets = json.loads(resp.read().decode("utf-8", errors="ignore"))
                urls = [str(t.get("url") or "") for t in targets if isinstance(t, dict)]
                if any(u.startswith(origin) for u in urls):
                    ready = True
                    break
        except Exception:
            pass
        time.sleep(0.25)

    return {
        "schema": "cotutorial.vm-browser-cdp/v1",
        "status": "ready" if ready else "launched_cdp_pending",
        "launched_via": "x11_subprocess",
        "display": display,
        "cdp_port": eff_port,
        "cdp_url": f"http://127.0.0.1:{eff_port}",
        "profile_dir": str(profile_dir),
        "command": shlex.join(argv),
        "requested_url": url,
    }


_GENERIC_DOMAIN_LABELS = frozenset(
    {"www", "app", "api", "web", "dev", "mail", "auth", "login", "cloud", "panel", "admin", "local", "localhost"}
)
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_MULTI_PART_TLDS = frozenset({"co.uk", "org.uk", "ac.uk", "com.au", "com.br", "co.jp", "com.pl", "net.pl", "org.pl"})


def _domain_base(host: str) -> tuple[str, str]:
    clean = str(host or "").strip().lstrip(".").lower().split(":", 1)[0]
    parts = [p for p in clean.split(".") if p]
    if len(parts) < 2:
        return clean, clean
    tail2 = ".".join(parts[-2:])
    if tail2 in _MULTI_PART_TLDS and len(parts) >= 3:
        reg = ".".join(parts[-3:])
        brand = parts[-3]
    else:
        reg = tail2
        brand = parts[-2]
    return reg, brand


def _host_matches_domain_family(cookie_host: str, target_host: str, extra_hosts: Sequence[str] = ()) -> bool:
    c_clean = str(cookie_host or "").strip().lstrip(".").lower().split(":", 1)[0]
    if not c_clean:
        return False
    c_parts = [p for p in c_clean.split(".") if p]
    _, c_brand = _domain_base(c_clean)
    for ref in (target_host, *tuple(extra_hosts)):
        t_clean = str(ref or "").strip().lstrip(".").lower().split(":", 1)[0]
        if not t_clean:
            continue
        t_reg, t_brand = _domain_base(t_clean)
        if c_clean == t_reg or c_clean.endswith("." + t_reg):
            return True
        if (
            len(t_brand) >= 4
            and t_brand not in _GENERIC_DOMAIN_LABELS
            and c_brand == t_brand
            and len(c_parts) >= 2
            and 2 <= len(c_parts[-1]) <= 4
        ):
            return True
    return False


def _normalize_cdp_cookie(
    *,
    host: str,
    name: str,
    value: str,
    path: str = "/",
    expiry: Any = 0,
    secure: bool = False,
    http_only: bool = False,
    same_site: Any = None,
) -> Optional[Dict[str, Any]]:
    clean_host = str(host or "").strip()
    clean_name = str(name or "")
    if not clean_host or not clean_name:
        return None
    cookie: Dict[str, Any] = {
        "name": clean_name,
        "value": str(value or ""),
        "domain": clean_host,
        "path": str(path or "/") or "/",
        "secure": bool(secure),
        "httpOnly": bool(http_only),
    }
    try:
        exp = int(expiry or 0)
    except (TypeError, ValueError):
        exp = 0
    if exp > 10_000_000_000:
        exp = exp // 1000
    if exp > 0:
        cookie["expires"] = float(exp)
    if same_site in (0, "None", "none") and bool(secure):
        cookie["sameSite"] = "None"
    elif same_site in (1, "Lax", "lax"):
        cookie["sameSite"] = "Lax"
    elif same_site in (2, "Strict", "strict"):
        cookie["sameSite"] = "Strict"
    return cookie


def _find_active_firefox_profile_dir(home: Path) -> Optional[Path]:
    for row in detect_host_browsers(home=home):
        if row.get("browser") != "firefox":
            continue
        for root_str in row.get("candidate_roots") or [row["profile_root"]]:
            root = Path(root_str)
            if not root.is_dir():
                continue
            sess_files = _firefox_session_files(root)
            if sess_files:
                return sess_files[0].parent.parent if sess_files[0].parent.name == "sessionstore-backups" else sess_files[0].parent
            cookie_files = sorted(root.glob("*/cookies.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True)
            if cookie_files:
                return cookie_files[0].parent
    return None


def _extract_firefox_session_bundle(url: str, *, home: Optional[Path] = None) -> Dict[str, Any]:
    """Read domain-family-scoped Firefox cookies + tab sessionStorage in-memory (zero secrets logged)."""
    base_home = (home or Path.home()).resolve()
    profile_dir = _find_active_firefox_profile_dir(base_home)
    if profile_dir is None or not profile_dir.is_dir():
        return {"cookies": [], "cookie_hosts": [], "session_storage": {}, "fallback_panel_url": None}

    target_parsed = urllib.parse.urlparse(url)
    target_host = (target_parsed.hostname or "").lower()
    target_sanitized = _sanitize_tab_url(url)
    uuid_match = _UUID_RE.search(target_parsed.path or "")
    target_uuid = uuid_match.group(0).lower() if uuid_match else ""

    extra_hosts: List[str] = []
    matched_tabs: List[Dict[str, Any]] = []
    fallback_panel_url: Optional[str] = None
    doc: Dict[str, Any] = {}

    for rel_cand in ("sessionstore-backups/recovery.jsonlz4", "sessionstore.jsonlz4"):
        cand = profile_dir / rel_cand
        if not cand.is_file():
            continue
        try:
            doc = json.loads(_decompress_mozlz4(cand.read_bytes()).decode("utf-8", errors="ignore"))
            break
        except Exception:
            doc = {}

    for win in doc.get("windows") or []:
        for tab in win.get("tabs") or []:
            entries = tab.get("entries") or []
            if not entries:
                continue
            idx = max(0, min(int(tab.get("index", 1)) - 1, len(entries) - 1))
            active_url = str(entries[idx].get("url") or "")
            active_sanitized = _sanitize_tab_url(active_url)
            url_matches = bool(active_url == url or (target_sanitized and active_sanitized == target_sanitized))
            sibling_uuid_match = bool(target_uuid and target_uuid in active_url.lower() and not url_matches)
            if url_matches or sibling_uuid_match:
                matched_tabs.append(tab)
                for e in entries[-8:]:
                    eh = urllib.parse.urlparse(str(e.get("url") or "")).hostname
                    if eh and _host_matches_domain_family(eh, target_host) and eh not in extra_hosts:
                        extra_hosts.append(eh)
                for orig in (tab.get("storage") or {}).keys():
                    oh = urllib.parse.urlparse(str(orig)).hostname
                    if oh and _host_matches_domain_family(oh, target_host) and oh not in extra_hosts:
                        extra_hosts.append(oh)
                if sibling_uuid_match and not fallback_panel_url and active_sanitized:
                    sh = urllib.parse.urlparse(active_sanitized).hostname or ""
                    if _host_matches_domain_family(sh, target_host) and sh not in extra_hosts:
                        extra_hosts.append(sh)
                    fallback_panel_url = active_sanitized

    merged_cookies: Dict[tuple[str, str, str], Dict[str, Any]] = {}
    cookies_db = profile_dir / "cookies.sqlite"
    if cookies_db.is_file():
        for uri in (f"file:{cookies_db}?mode=ro&immutable=1", f"file:{cookies_db}?mode=ro"):
            con = None
            try:
                con = sqlite3.connect(uri, uri=True, timeout=0.5)
                rows = con.execute(
                    "SELECT host, name, value, path, expiry, isSecure, isHttpOnly, sameSite FROM moz_cookies"
                ).fetchall()
                for host, name, value, cpath, expiry, is_sec, is_http, ss in rows:
                    if not _host_matches_domain_family(str(host or ""), target_host, extra_hosts):
                        continue
                    item = _normalize_cdp_cookie(
                        host=str(host or ""),
                        name=str(name or ""),
                        value=str(value or ""),
                        path=str(cpath or "/"),
                        expiry=expiry,
                        secure=bool(is_sec),
                        http_only=bool(is_http),
                        same_site=ss,
                    )
                    if item:
                        merged_cookies[(item["domain"], item["name"], item["path"])] = item
                break
            except sqlite3.Error:
                continue
            finally:
                if con is not None:
                    con.close()

    for c in doc.get("cookies") or []:
        if not isinstance(c, dict):
            continue
        chost = str(c.get("host") or "")
        if not _host_matches_domain_family(chost, target_host, extra_hosts):
            continue
        item = _normalize_cdp_cookie(
            host=chost,
            name=str(c.get("name") or ""),
            value=str(c.get("value") or ""),
            path=str(c.get("path") or "/"),
            expiry=c.get("expiry", 0),
            secure=bool(c.get("secure", False)),
            http_only=bool(c.get("httponly", c.get("httpOnly", False))),
            same_site=c.get("sameSite"),
        )
        if item:
            merged_cookies[(item["domain"], item["name"], item["path"])] = item

    session_storage: Dict[str, Dict[str, str]] = {}
    for tab in matched_tabs:
        storage = tab.get("storage") or {}
        if not isinstance(storage, dict):
            continue
        for origin_key, kv in storage.items():
            if not isinstance(kv, dict) or not kv:
                continue
            oh = urllib.parse.urlparse(str(origin_key)).hostname or ""
            if not _host_matches_domain_family(oh, target_host, extra_hosts):
                continue
            bucket = session_storage.setdefault(str(origin_key).rstrip("/"), {})
            for sk, sv in kv.items():
                if isinstance(sk, str) and isinstance(sv, str):
                    bucket[sk] = sv

    cookies_list = list(merged_cookies.values())
    cookie_hosts = sorted({str(c["domain"]) for c in cookies_list})
    return {
        "cookies": cookies_list,
        "cookie_hosts": cookie_hosts,
        "session_storage": session_storage,
        "fallback_panel_url": fallback_panel_url,
    }


def _ws_read_exact(sock: socket.socket, buf: bytearray, count: int) -> bytes:
    while len(buf) < count:
        chunk = sock.recv(max(4096, count - len(buf)))
        if not chunk:
            raise EOFError("CDP WebSocket closed unexpectedly")
        buf.extend(chunk)
    out = bytes(buf[:count])
    del buf[:count]
    return out


def _ws_recv_message(sock: socket.socket, buf: bytearray) -> Optional[str]:
    assembled = bytearray()
    while True:
        hdr = _ws_read_exact(sock, buf, 2)
        fin = (hdr[0] & 0x80) != 0
        opcode = hdr[0] & 0x0F
        masked = (hdr[1] & 0x80) != 0
        length = hdr[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", _ws_read_exact(sock, buf, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _ws_read_exact(sock, buf, 8))[0]
        mask_key = _ws_read_exact(sock, buf, 4) if masked else b""
        payload = bytearray(_ws_read_exact(sock, buf, length))
        if masked:
            for i in range(length):
                payload[i] ^= mask_key[i % 4]
        if opcode == 0x8:
            return None
        if opcode in (0x9, 0xA):
            continue
        assembled.extend(payload)
        if fin:
            return assembled.decode("utf-8", errors="replace")


def _cdp_send_commands(ws_url: str, commands: Sequence[Dict[str, Any]], *, timeout: float = 5.0) -> List[Dict[str, Any]]:
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("CDP WebSocket transfer is restricted to loopback")
    port = int(parsed.port or 9224)
    ws_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    key = base64.b64encode(os.urandom(16)).decode("ascii")

    results: List[Dict[str, Any]] = []
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        req = (
            f"GET {ws_path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket handshake closed")
            buf.extend(chunk)
        sep = buf.index(b"\r\n\r\n")
        head = bytes(buf[:sep]).decode("ascii", errors="ignore")
        del buf[: sep + 4]
        if "101 " not in head.splitlines()[0]:
            raise RuntimeError("CDP WebSocket handshake rejected")

        for cmd_idx, cmd in enumerate(commands, 1):
            req_id = int(cmd.get("id") or cmd_idx)
            msg = json.dumps({"id": req_id, "method": cmd["method"], "params": cmd.get("params") or {}})
            send_masked(sock, msg)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                raw_frame = _ws_recv_message(sock, buf)
                if raw_frame is None:
                    raise RuntimeError(f"CDP WebSocket closed before response to {cmd['method']}")
                try:
                    parsed_msg = json.loads(raw_frame)
                except ValueError:
                    continue
                if isinstance(parsed_msg, dict) and parsed_msg.get("id") == req_id:
                    if parsed_msg.get("error"):
                        err_msg = str((parsed_msg["error"] or {}).get("message") or "unknown")
                        raise RuntimeError(f"CDP {cmd['method']} error: {err_msg}")
                    results.append(parsed_msg.get("result") or {})
                    break
            else:
                raise TimeoutError(f"CDP timed out waiting for {cmd['method']}")
    return results


def _cdp_inject_session_and_navigate(
    *,
    cdp_port: int,
    url: str,
    cookies: List[Dict[str, Any]],
    session_storage: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Open a blank tab on loopback CDP, inject scoped cookies/sessionStorage, and navigate."""
    req = urllib.request.Request(f"http://127.0.0.1:{int(cdp_port)}/json/new?about:blank", method="PUT")
    with urllib.request.urlopen(req, timeout=3.0) as resp:
        target = json.loads(resp.read().decode("utf-8", errors="ignore"))
    ws_url = str(target.get("webSocketDebuggerUrl") or "")
    target_id = str(target.get("id") or "")
    if not ws_url:
        raise RuntimeError(f"CDP target missing webSocketDebuggerUrl on port {cdp_port}")

    commands: List[Dict[str, Any]] = [
        {"id": 1, "method": "Network.enable", "params": {}},
        {"id": 2, "method": "Page.enable", "params": {}},
    ]
    next_id = 3
    for i in range(0, len(cookies), 50):
        chunk = cookies[i : i + 50]
        if chunk:
            commands.append({"id": next_id, "method": "Network.setCookies", "params": {"cookies": chunk}})
            next_id += 1

    storage_keys_count = sum(len(v) for v in session_storage.values() if isinstance(v, dict))
    if session_storage and storage_keys_count > 0:
        storage_literal = json.dumps(session_storage, ensure_ascii=False)
        preload_js = (
            "(function(){var m="
            + storage_literal
            + ";var d=m[window.location.origin];if(!d)return;for(var k of Object.keys(d)){try{window.sessionStorage.setItem(k,String(d[k]));}catch(e){}}})();"
        )
        commands.append(
            {"id": next_id, "method": "Page.addScriptToEvaluateOnNewDocument", "params": {"source": preload_js}}
        )
        next_id += 1

    commands.append({"id": next_id, "method": "Page.navigate", "params": {"url": url}})
    next_id += 1
    commands.append({"id": next_id, "method": "Page.bringToFront", "params": {}})

    _cdp_send_commands(ws_url, commands)
    return {
        "transferred": True,
        "target_id": target_id,
        "cookies_transferred": len(cookies),
        "session_storage_origins": sorted(session_storage.keys()),
        "session_storage_keys_count": storage_keys_count,
    }


def open_selected_tab_in_twinerd(
    *,
    browser: str,
    url: str,
    vm: str = "default",
    display: Optional[str] = None,
    novnc_url: Optional[str] = None,
    cdp_port: int = 9224,
    clone_domain: bool = False,
    transfer_session: bool = True,
    execute: bool = False,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Open a selected tab URL in Twinerd X11 Chrome CDP matched to the active noVNC display."""
    safe_url = validate_open_tab_url(url)
    domain = urllib.parse.urlparse(safe_url).hostname or ""
    norm_browser = (browser or "auto").strip().lower()
    if norm_browser == "all":
        norm_browser = "auto"

    resolved = resolve_live_twinerd_display(display=display, novnc_url=novnc_url, vm=vm)
    resolved_display = str(resolved.get("display") or ":100")
    resolved_novnc = resolved.get("novnc_url")
    resolved_geom = str(resolved.get("geometry") or "1024x768")
    disp_num = resolved_display.lstrip(":") or "100"
    base_home = (home or Path.home()).resolve()
    profile_dir = base_home / ".local" / "share" / "twinerd" / "vms" / vm / "home" / f"picker-display-{disp_num}"

    clone_plan = None
    clone_exec = None
    if clone_domain:
        clone_plan = build_browser_clone_plan(
            browser=norm_browser,
            vm_name=vm,
            domains=[domain] if domain else None,
            home=home,
        )
        if execute:
            selected_b = str(clone_plan.get("selected_browser") or norm_browser)
            clone_exec = execute_browser_clone_snapshot(selected_b, vm, home=home)

    session_transfer: Optional[Dict[str, Any]] = None
    launch_res: Optional[Dict[str, Any]] = None
    if execute and transfer_session and norm_browser in ("firefox", "auto"):
        bundle = _extract_firefox_session_bundle(safe_url, home=base_home)
        if bundle["cookies"] or bundle["session_storage"]:
            owned_port = _live_profile_cdp_port(profile_dir)
            if owned_port is None:
                launch_res = _launch_chrome_on_x11_display(
                    url="about:blank",
                    display=resolved_display,
                    profile_dir=profile_dir,
                    cdp_port=cdp_port,
                    geometry=resolved_geom,
                    execute=True,
                )
                eff_port = int(launch_res.get("cdp_port") or cdp_port)
            else:
                eff_port = owned_port
            transfer_res = _cdp_inject_session_and_navigate(
                cdp_port=eff_port,
                url=safe_url,
                cookies=bundle["cookies"],
                session_storage=bundle["session_storage"],
            )
            if launch_res is None:
                launch_res = {
                    "schema": "cotutorial.vm-browser-cdp/v1",
                    "status": "ready",
                    "launched_via": "cdp_session_transfer",
                    "display": resolved_display,
                    "cdp_port": eff_port,
                    "cdp_url": f"http://127.0.0.1:{eff_port}",
                    "profile_dir": str(profile_dir),
                    "command": f"CDP session transfer -> {safe_url}",
                    "requested_url": safe_url,
                }
            else:
                launch_res["status"] = "ready"
                launch_res["requested_url"] = safe_url
            session_transfer = {
                **transfer_res,
                "cookie_hosts": bundle["cookie_hosts"],
                "fallback_panel_url": bundle["fallback_panel_url"],
            }

    if launch_res is None:
        launch_res = _launch_chrome_on_x11_display(
            url=safe_url,
            display=resolved_display,
            profile_dir=profile_dir,
            cdp_port=cdp_port,
            geometry=resolved_geom,
            execute=execute,
        )

    return {
        "schema": "cotutorial.browser-tab-open/v1",
        "browser": norm_browser,
        "url": safe_url,
        "domain": domain,
        "vm_name": vm,
        "display": resolved_display,
        "cdp_url": launch_res.get("cdp_url"),
        "execute": bool(execute),
        "novnc_url": resolved_novnc,
        "tellmesh_connect_url": TELLMESH_TWINERD_CONNECT_URL,
        "clone_plan": clone_plan,
        "clone_execution": clone_exec,
        "session_transfer": session_transfer,
        "launch": launch_res,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m cotutorial.browser_picker",
        description="List and open one of the 10 most recent tabs across Firefox/Chrome/Chromium/Brave in Twinerd.",
    )
    parser.add_argument("--browser", choices=("all", "auto", "firefox", "chrome", "chromium", "brave"), default=None)
    parser.add_argument("--tab", type=int, default=None, help="1-based index of the tab to select")
    parser.add_argument("--url", default=None, help="Explicit HTTP(S) URL override instead of --tab")
    parser.add_argument("--limit", type=int, default=10, help="Maximum recent tabs per view (1-50, default 10)")
    parser.add_argument("--list-only", action="store_true", help="List detected browsers and top tabs, then exit")
    parser.add_argument("--vm", default="default", help="Twinerd target/VM name (default: default)")
    parser.add_argument("--display", default=None, help="Override X display for Twinerd browser launch (e.g. :100)")
    parser.add_argument("--novnc-url", default=None, help="Bind browser launch to the X11 display behind this noVNC URL")
    parser.add_argument("--cdp-port", type=int, default=9224, help="Chrome CDP port in Twinerd (default: 9224)")
    parser.add_argument("--clone-domain", action="store_true", help="Build (and if --execute, snapshot) domain clone")
    parser.add_argument("--no-transfer-session", action="store_true", help="Disable automatic domain-scoped cookie/sessionStorage CDP transfer")
    parser.add_argument("--execute", action="store_true", help="Launch selected URL in Twinerd browser")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.list_only:
            snapshot = list_recent_browser_tabs(browser=args.browser or "all", limit=args.limit)
            if args.json:
                print(json.dumps(snapshot, indent=2, ensure_ascii=False))
            else:
                print(format_browser_tab_menu(snapshot))
            return 0

        if args.url is not None or args.tab is not None:
            snapshot = list_recent_browser_tabs(browser=args.browser or "all", limit=args.limit)
            selection = select_browser_and_tab(
                snapshot,
                browser=args.browser or "all",
                tab_index=args.tab,
                url=args.url,
            )
        else:
            selection = interactive_pick_browser_and_tab(limit=args.limit, browser=args.browser)

        result = open_selected_tab_in_twinerd(
            browser=selection["browser"],
            url=selection["url"],
            vm=args.vm,
            display=args.display,
            novnc_url=args.novnc_url,
            cdp_port=args.cdp_port,
            clone_domain=bool(args.clone_domain),
            transfer_session=not bool(args.no_transfer_session),
            execute=bool(args.execute),
        )
        result["selection"] = selection
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print(f"Selected: [{selection['browser']}] {selection['url']}")
            print(f"Launch status: {result['launch'].get('status')} | cmd: {result['launch'].get('command')}")
            if result.get("novnc_url"):
                print(f"noVNC: !{result['novnc_url']}")
            print(f"TellMesh: !{result['tellmesh_connect_url']}")
        return 0
    except ValueError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
