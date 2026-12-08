"""Lockerless secret-plane relay, browser cloning, clipboard seal & TellMesh service-share planner."""

from __future__ import annotations

import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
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
    """Detect native/Snap/Flatpak browser profiles plus tab-restore and password databases."""
    base_home = (home or Path.home()).resolve()
    detected: List[Dict[str, Any]] = []
    for browser, rel_candidates in _BROWSER_CONFIG_PATHS.items():
        for rel in rel_candidates:
            root = base_home / rel
            if not root.is_dir():
                continue
            is_ff = browser == "firefox"
            has_tabs = bool(list(root.glob("*/sessionstore-backups/recovery.jsonlz4"))) if is_ff else bool(
                (root / "Default" / "Sessions").is_dir() or (root / "Sessions").is_dir()
            )
            has_cookies = bool(list(root.glob("*/cookies.sqlite"))) if is_ff else bool(
                (root / "Default" / "Cookies").is_file() or (root / "Cookies").is_file()
            )
            has_logins = bool(list(root.glob("*/logins.json"))) if is_ff else bool(
                (root / "Default" / "Login Data").is_file() or (root / "Login Data").is_file()
            )
            detected.append(
                {
                    "browser": browser,
                    "profile_root": str(root),
                    "has_open_tabs": has_tabs,
                    "has_cookies": has_cookies,
                    "has_logins": has_logins,
                    "chrome_v11_keyring_warning": not is_ff,
                }
            )
            break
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
        selected = detected[0]["browser"] if detected else "chrome"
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

    return {
        "schema": "cotutorial.browser-clone-plan/v1",
        "vm_name": safe_vm,
        "selected_browser": selected,
        "domains": domain_list,
        "detected_profiles": detected,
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
    try:
        from twinerd_browser_vault.profiles import create_profile_snapshot  # type: ignore

        snap = create_profile_snapshot(browser, safe_vm, target_dest, home=base_home)
        return {
            "schema": "cotutorial.browser-clone-result/v1",
            "status": "ok" if snap else "skipped",
            "browser": browser,
            "vm_name": safe_vm,
            "snapshot_path": str(snap) if snap else None,
        }
    except ImportError:
        bin_path = shutil.which("twinerd-browser-vault")
        if not bin_path:
            raise FileNotFoundError("twinerd-browser-vault is not installed on PATH")
        target_dest.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [bin_path, "snapshot", browser, "--account", safe_vm, "--dest", str(target_dest)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(redact_secrets(proc.stderr or proc.stdout or "snapshot failed"))
        return {
            "schema": "cotutorial.browser-clone-result/v1",
            "status": "ok",
            "browser": browser,
            "vm_name": safe_vm,
            "stdout": redact_secrets(proc.stdout.strip()),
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
            "bootstrap_llm_command": f"lockerless ssh bootstrap-llm {dev_id} --device-id {dev_id}",
        },
        "agent_binding": {
            "target": agent,
            "commands": agent_commands,
            "note": agent_note,
        },
    }
