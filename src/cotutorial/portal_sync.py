"""Portal `/v1/runs` persistence, local run discovery, and stdlib CDP browser scenario executor."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import time
import urllib.parse
from cotutorial.ws import send_masked

_ws_send_masked = send_masked
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from cotutorial import redact_secrets
from cotutorial.runner import runs_directory

DEFAULT_API_BASE = "https://api.cotutorial.com"


_COMMAND_KEYS = {"command", "cmd", "shell", "bang_commands", "commands"}
_IDENTITY_KEYS = {"id", "step_id", "name", "entry_id"}


def _redact_command(text: str) -> str:
    """Redact secret-looking arguments while keeping the command name intact.

    A stored registry step is only runnable when argv[0] survives verbatim. Redacting the
    whole string rewrites the program name (``plesk-keygen-api-vault`` became
    ``ple[REDACTED:API_KEY]``) and every later run dies with exit 127. Secrets can only
    appear in arguments, so only arguments are redacted.
    """
    raw = str(text)
    try:
        argv = shlex.split(raw)
    except ValueError:
        return redact_secrets(raw)
    if not argv:
        return redact_secrets(raw)
    return shlex.join([argv[0]] + [redact_secrets(token) for token in argv[1:]])


def _redact_obj(val: Any) -> Any:
    if isinstance(val, str):
        return redact_secrets(val)
    if isinstance(val, list):
        return [_redact_obj(x) for x in val]
    if isinstance(val, dict):
        out: Dict[str, Any] = {}
        for key, item in val.items():
            name = str(key)
            lowered = name.lower()
            if lowered in _IDENTITY_KEYS and isinstance(item, str):
                out[name] = item  # identifiers address the entry; redaction breaks lookups
            elif lowered in _COMMAND_KEYS and isinstance(item, str):
                out[name] = _redact_command(item)
            elif lowered in _COMMAND_KEYS and isinstance(item, list):
                # A list of commands (bang_commands) is several argv[0]s, not one blob:
                # redacting each element as a whole rewrote program names.
                out[name] = [
                    _redact_command(element) if isinstance(element, str) else _redact_obj(element)
                    for element in item
                ]
            else:
                out[name] = _redact_obj(item)
        return out
    return val


def _load_personauth_bearer() -> str:
    cred_path = Path(os.environ.get("COTUTORIAL_CREDENTIALS_PATH") or (Path.home() / ".config" / "cotutorial" / "credentials.json"))
    if not cred_path.is_file():
        return ""
    try:
        data = json.loads(cred_path.read_text(encoding="utf-8"))
        return str(data.get("access_token") or data.get("token") or "").strip()
    except Exception:
        return ""


def _auth_headers(bearer_token: Optional[str] = None, *, content_type: bool = False) -> Dict[str, str]:
    headers: Dict[str, str] = {"Accept": "application/json", "User-Agent": "cotutorial-cli/0.6"}
    if content_type:
        headers["Content-Type"] = "application/json"
    tok = (bearer_token if bearer_token is not None else _load_personauth_bearer()).strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def list_local_runs(*, limit: int = 50, base: Optional[Path] = None) -> List[Dict[str, Any]]:
    """List saved `cotutorial.run-state/v1` scenario runs sorted newest first."""
    rdir = runs_directory(base)
    if not rdir.is_dir():
        return []
    rows: List[Dict[str, Any]] = []
    scan_dir = rdir / "google-scans"
    files = list(rdir.glob("*.json"))
    if scan_dir.is_dir() and not scan_dir.is_symlink():
        files.extend(scan_dir.glob("google_scan_*.json"))
    files.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for path in files[: max(1, min(limit * 2, 200))]:
        if path.parent == scan_dir:
            from cotutorial.scan_progress import read_status

            row = read_status(path.stem, scan_dir)
            if row["overall_status"] == "UNKNOWN":
                row.update(run_id=path.stem, title="Google scan", step_results={}, saved_at=None,
                           template_id="google-scan", scenario_id="google-scan", goal_text="", tutorial={})
            rows.append(row)
            if len(rows) >= limit:
                break
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(doc, dict) or "scan" in doc or doc.get("schema") != "cotutorial.run-state/v1":
            continue
        tut = doc.get("tutorial") if isinstance(doc.get("tutorial"), dict) else {}
        run = doc.get("run") if isinstance(doc.get("run"), dict) else {}
        run_id = str(run.get("run_id") or path.stem)
        rows.append(
            {
                "run_id": run_id,
                "template_id": str(run.get("tutorial_id") or tut.get("id") or "custom"),
                "scenario_id": str(tut.get("id") or run.get("tutorial_id") or run_id),
                "title": str(tut.get("title") or run.get("tutorial_id") or run_id),
                "goal_text": redact_secrets(str(tut.get("summary") or tut.get("title") or "")),
                "overall_status": str(run.get("overall_status") or "planned"),
                "step_results": _redact_obj(run.get("step_results") or {}),
                "saved_at": int(doc.get("saved_at") or path.stat().st_mtime),
                "tutorial": _redact_obj(tut),
                "path": str(path),
            }
        )
        if len(rows) >= limit:
            break
    return rows


def save_executed_run_to_portal(
    tutorial: Dict[str, Any],
    *,
    run_state: Optional[Dict[str, Any]] = None,
    api_base: Optional[str] = None,
    status: str = "",
    source: str = "cotutorial-cli",
    vm_name: str = "default",
    reusable: bool = True,
    uribus_events: Optional[List[Dict[str, Any]]] = None,
    reused_from_run_id: Optional[str] = None,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Persist an executed or planned Co-Tutorial scenario run to `api.cotutorial.com/v1/runs`."""
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    rstate = dict(run_state or {})
    overall = str(rstate.get("overall_status") or ("completed" if not status else status)).strip().lower()
    eff_status = status.strip().lower() or ("executed" if overall in {"completed", "passed", "succeeded", "executed"} else overall)
    tpl_id = str(rstate.get("tutorial_id") or tutorial.get("id") or "custom-scenario")
    payload: Dict[str, Any] = {
        "run_id": str(rstate.get("run_id") or f"run_{tpl_id}_{secrets.token_hex(4)}"),
        "template_id": tpl_id,
        "scenario_id": str(tutorial.get("scenario_id") or tpl_id),
        "title": str(tutorial.get("title") or tpl_id),
        "goal_text": str(tutorial.get("summary") or tutorial.get("title") or tpl_id),
        "status": eff_status,
        "overall_status": overall,
        "reusable": bool(reusable),
        "source": source,
        "vm_name": vm_name,
        "step_results": _redact_obj(rstate.get("step_results") or {}),
        "uribus_events": _redact_obj(list(uribus_events or [])[:150]),
        "plan": _redact_obj(tutorial),
    }
    if reused_from_run_id:
        payload["reused_from_run_id"] = reused_from_run_id

    req = urllib.request.Request(
        f"{base}/v1/runs",
        data=json.dumps(_redact_obj(payload), ensure_ascii=False).encode("utf-8"),
        headers=_auth_headers(content_type=True),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def list_portal_executed_runs(
    *,
    api_base: Optional[str] = None,
    status: str = "executed",
    reusable: Optional[bool] = True,
    limit: int = 50,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Fetch executed scenarios list from `api.cotutorial.com/v1/runs` for reuse."""
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    params: Dict[str, str] = {"status": status, "limit": str(limit), "include_plan": "1"}
    if reusable is not None:
        params["reusable"] = "1" if reusable else "0"
    url = f"{base}/v1/runs?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=_auth_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


_GH_PR_RE = re.compile(r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)")
_CLOSED_RUN_STATUSES = {
    "superseded",
    "dismissed",
    "stale",
    "resolved",
    "completed",
    "executed",
    "passed",
    "succeeded",
    "deployed",
    "verified",
    "canceled",
}


def patch_portal_run(
    run_id: str,
    updates: Dict[str, Any],
    *,
    api_base: Optional[str] = None,
    bearer_token: Optional[str] = None,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Patch an existing portal run on `api.cotutorial.com/v1/runs/{id}`."""
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    rid = urllib.parse.quote(str(run_id), safe="")
    req = urllib.request.Request(
        f"{base}/v1/runs/{rid}",
        data=json.dumps(_redact_obj(dict(updates)), ensure_ascii=False).encode("utf-8"),
        headers=_auth_headers(bearer_token=bearer_token, content_type=True),
        method="PATCH",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _default_pr_state_checker(owner: str, repo: str, pr_num: str) -> Optional[Dict[str, Any]]:
    try:
        proc = subprocess.run(
            ["gh", "api", f"repos/{owner}/{repo}/pulls/{pr_num}", "--jq", "{state:.state,merged:.merged}"],
            capture_output=True,
            text=True,
            timeout=12,
        )
        if proc.returncode != 0:
            return None
        info = json.loads(proc.stdout)
        return info if isinstance(info, dict) else None
    except Exception:
        return None


def _is_open_portal_queue_run(run: Dict[str, Any]) -> bool:
    st = str(run.get("status") or "").strip().lower()
    ov = str(run.get("overall_status") or st).strip().lower()
    if st in _CLOSED_RUN_STATUSES or ov in _CLOSED_RUN_STATUSES:
        return False
    if ov == "awaiting_human" or st == "awaiting_human":
        return True
    return any(isinstance(s, dict) and s.get("status") == "awaiting_human" for s in (run.get("steps_summary") or []))


def revalidate_portal_runs(
    *,
    api_base: Optional[str] = None,
    apply: bool = False,
    pr_state_checker=None,
    now: Optional[int] = None,
    limit: int = 50,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Inspect open portal queue runs for duplicates or closed PRs and optionally patch them."""
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    checker = pr_state_checker or _default_pr_state_checker
    req = urllib.request.Request(f"{base}/v1/runs?limit={int(limit)}", headers=_auth_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        listing = json.loads(resp.read().decode("utf-8"))

    raw_runs = listing.get("runs") if isinstance(listing.get("runs"), list) else []
    open_runs = [r for r in raw_runs if isinstance(r, dict) and _is_open_portal_queue_run(r)]
    open_runs.sort(
        key=lambda r: (int(r.get("updated_at") or 0), int(r.get("created_at") or 0), str(r.get("run_id") or "")),
        reverse=True,
    )

    now_ts = int(now if now is not None else time.time())
    seen_scenarios: set[str] = set()
    actions: List[Dict[str, Any]] = []

    for run in open_runs:
        run_id = str(run.get("run_id") or "")
        scenario_id = str(run.get("scenario_id") or run.get("template_id") or run_id)
        updated_at = int(run.get("updated_at") or 0)
        age_seconds = max(0, now_ts - updated_at) if updated_at > 0 else 0

        if scenario_id in seen_scenarios:
            entry: Dict[str, Any] = {
                "run_id": run_id,
                "scenario_id": scenario_id,
                "age_seconds": age_seconds,
                "recommended_action": "superseded",
                "applied": False,
            }
            if apply:
                patch_portal_run(run_id, {"status": "superseded", "overall_status": "superseded"}, api_base=base, timeout=timeout)
                entry["applied"] = True
            actions.append(entry)
            continue
        seen_scenarios.add(scenario_id)

        recommended = "keep_open"
        reason = "awaiting_decision"
        try:
            plan_req = urllib.request.Request(f"{base}/v1/plans/{urllib.parse.quote(run_id, safe='')}", headers=_auth_headers())
            with urllib.request.urlopen(plan_req, timeout=timeout) as p_resp:
                plan = json.loads(p_resp.read().decode("utf-8"))
        except Exception:
            plan = {}

        prs: set[tuple[str, str, str]] = set()
        has_tellmesh_pending = False
        for step in (plan.get("steps") or []):
            if not isinstance(step, dict):
                continue
            step_status = str(step.get("status") or "pending").lower()
            for link in (step.get("bang_links") or []):
                text = str(link)
                m = _GH_PR_RE.search(text)
                if m:
                    prs.add((m.group(1), m.group(2), m.group(3)))
                if "tellmesh.com" in text.lower() and step_status not in {"passed", "done"}:
                    has_tellmesh_pending = True

        if prs and not has_tellmesh_pending:
            states = [checker(owner, repo, pr_num) for (owner, repo, pr_num) in sorted(prs)]
            if all(isinstance(st, dict) and (st.get("merged") is True or st.get("state") == "closed") for st in states):
                recommended = "resolved"
                reason = f"all_prs_closed_or_merged:{len(prs)}"

        entry = {
            "run_id": run_id,
            "scenario_id": scenario_id,
            "age_seconds": age_seconds,
            "recommended_action": recommended,
            "reason": reason,
            "applied": False,
        }
        if apply and recommended == "resolved":
            patch_portal_run(run_id, {"status": "resolved", "overall_status": "completed"}, api_base=base, timeout=timeout)
            entry["applied"] = True
        actions.append(entry)

    return {
        "schema": "cotutorial.runs-revalidation/v1",
        "apply": bool(apply),
        "before_open": len(open_runs),
        "superseded": sum(1 for a in actions if a["recommended_action"] == "superseded"),
        "resolved": sum(1 for a in actions if a["recommended_action"] == "resolved"),
        "kept_open": sum(1 for a in actions if a["recommended_action"] == "keep_open"),
        "actions": actions,
    }


def save_user_registry_tutorial(
    tutorial: Dict[str, Any],
    *,
    visibility: str = "private",
    scope: str = "",
    category: str = "custom",
    api_base: Optional[str] = None,
    bearer_token: Optional[str] = None,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """Persist a private or WellManifest-shared tutorial in the user's PersonAuth registry."""
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    tok = (bearer_token if bearer_token is not None else _load_personauth_bearer()).strip()
    if not tok:
        raise RuntimeError("PersonAuth credentials required (~/.config/cotutorial/credentials.json) to save user tutorial.")
    vis = "shared" if str(visibility).strip().lower() == "shared" else "private"
    tid = str(tutorial.get("id") or "custom-tutorial").strip()
    payload: Dict[str, Any] = {
        "id": tid,
        "title": str(tutorial.get("title") or tid),
        "summary": str(tutorial.get("summary") or tutorial.get("goal_text") or tutorial.get("title") or tid),
        "visibility": vis,
        "scope": scope.strip() if vis == "shared" else f"local/private/{tid}",
        "category": str(tutorial.get("category") or category),
        "category_label": str(tutorial.get("category_label") or category),
        "portals": list(tutorial.get("portals") or ["personauth.com", "user.cotutorial.com"]),
        "steps": _redact_obj(list(tutorial.get("steps") or [])),
        "source": str(tutorial.get("source") or "cotutorial-cli"),
    }
    req = urllib.request.Request(
        f"{base}/v1/user/tutorials",
        data=json.dumps(_redact_obj(payload), ensure_ascii=False).encode("utf-8"),
        headers=_auth_headers(tok, content_type=True),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def list_user_registry_tutorials(
    *,
    visibility: str = "all",
    api_base: Optional[str] = None,
    bearer_token: Optional[str] = None,
    limit: int = 100,
    timeout: float = 12.0,
) -> Dict[str, Any]:
    """List private/shared user tutorials from `api.cotutorial.com/v1/user/tutorials`."""
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    params = urllib.parse.urlencode({"visibility": visibility, "limit": str(limit)})
    req = urllib.request.Request(f"{base}/v1/user/tutorials?{params}", headers=_auth_headers(bearer_token))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _local_tutorial_reference(raw: str) -> bool:
    """Distinguish local file arguments from registry names and free text."""
    if raw.lower().startswith("file:") or re.match(r"^[A-Za-z]:[\\/]", raw):
        return True
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", raw):
        return False
    path = raw.replace("\\", "/")
    if path.startswith(("/", "./", "../", "~/")):
        return True
    # Reserve JSON filenames for local tutorials. Registry names with a JSON
    # suffix remain addressable through their explicit portal URLs.
    if path.lower().endswith(".json"):
        return True
    prefix, slash, _ = path.partition("/")
    if slash and not any(ch.isspace() for ch in prefix):
        return True
    candidate = Path(raw)
    return candidate.exists() or candidate.is_symlink()


def get_user_registry_tutorial(
    target_id_or_url: str,
    *,
    api_base: Optional[str] = None,
    bearer_token: Optional[str] = None,
    timeout: float = 12.0,
) -> Optional[Dict[str, Any]]:
    """Fetch a private or shared tutorial by id or URL from `/v1/user/tutorials/{id}`."""
    raw = (target_id_or_url or "").strip()
    if not raw:
        return None
    # The runner has already consumed valid local files. A registry miss can
    # trigger text generation, so returning None here would leak a local path.
    if _local_tutorial_reference(raw):
        from cotutorial.runner import TutorialNotFoundError

        raise TutorialNotFoundError(
            "Cannot load the local tutorial. Check the file path and use a JSON tutorial object."
        )
    base = (api_base or os.environ.get("COTUTORIAL_API_BASE") or DEFAULT_API_BASE).rstrip("/")
    if raw.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(raw)
        if parsed.path.startswith("/v1/user/tutorials/") or parsed.path.startswith("/v1/plans/"):
            url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        else:
            qs = urllib.parse.parse_qs(parsed.query)
            tid = str((qs.get("template") or qs.get("run") or [""])[0]).strip()
            if not tid:
                return None
            url = f"{base}/v1/user/tutorials/{urllib.parse.quote(tid, safe='')}"
    else:
        url = f"{base}/v1/user/tutorials/{urllib.parse.quote(raw, safe='')}"
    req = urllib.request.Request(url, headers=_auth_headers(bearer_token))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
            return doc if isinstance(doc, dict) and doc.get("id") else None
    except Exception:
        return None


def tutorial_from_registry_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a registry tutorial/plan JSON document into `Tutorial.from_dict()` shape."""
    import re as _re

    tid = str(doc.get("id") or "custom-tutorial").strip()
    title = str(doc.get("title") or tid)
    summary = str(doc.get("summary") or doc.get("goal_text") or title)
    raw_steps = list(doc.get("steps") or [])
    norm_steps: List[Dict[str, Any]] = []
    prev_id: Optional[str] = None
    for idx, step in enumerate(raw_steps):
        if not isinstance(step, dict):
            continue
        sid = str(step.get("id") or f"step-{idx + 1}").strip() or f"step-{idx + 1}"
        cmd = str(step.get("command") or "").strip()
        bang_cmds = [
            str(c).strip()
            for c in (step.get("bang_commands") or ([cmd] if cmd else []))
            if str(c).strip()
        ]
        bang_links = list(step.get("bang_links") or [])
        m_open = _re.match(r"^open\s+['\"]?(https?://\S+?)['\"]?\s*$", cmd, _re.I)
        if not bang_links and m_open:
            bang_links.append(m_open.group(1))
        actor = str(step.get("actor") or ("human" if (bang_links and "cotutorial" not in cmd) else "machine"))
        kind = str(step.get("kind") or ("manual" if actor == "human" else "write"))
        if bang_cmds and kind == "read":
            kind = "write"
        deps = list(step.get("depends_on") if isinstance(step.get("depends_on"), list) else ([prev_id] if prev_id else []))
        actions = list(step.get("actions") or [])
        # A shell read probe has its own opt-in and timeout. Inventing a proc://
        # action here makes URI Bus reject the plan before it can report that
        # the shell probe was refused. Keep all explicitly declared actions.
        probe = step.get("probe")
        shell_read = (
            actor == "machine" and kind == "read" and not step.get("uri")
            and isinstance(probe, dict) and probe.get("type") == "shell"
        )
        if not actions and not shell_read:
            if bang_cmds:
                timeout_raw = step.get("timeout_seconds") or 3600
                try:
                    timeout_seconds = max(1, int(timeout_raw))
                except (TypeError, ValueError):
                    timeout_seconds = 3600
                actions = [
                    {
                        "uri": "shell://local/exec",
                        "payload": {"command": c, "shell": True, "timeout_seconds": timeout_seconds},
                    }
                    for c in bang_cmds
                ]
            else:
                actions = [{"uri": str(step.get("uri") or f"proc://cotutorial/registry/{tid}/{sid}")}]
        norm_steps.append(
            {
                "id": sid,
                "title": str(step.get("title") or sid),
                "actor": actor,
                "kind": kind,
                "description": str(step.get("description") or cmd or step.get("title") or sid),
                "depends_on": deps,
                "probe": probe,
                "bang_links": bang_links,
                "bang_commands": bang_cmds,
                "boundary_code": step.get("boundary_code"),
                "requires_grant": bool(step.get("requires_grant", False)),
                "actions": actions,
            }
        )
        prev_id = sid
    return {
        "schema": "cotutorial.tutorial/v1",
        "id": tid,
        "title": title,
        "summary": summary,
        "generator": str(doc.get("source") or "user-registry"),
        "steps": norm_steps,
    }


def _ws_read_frame(sock: socket.socket) -> str:
    def _recv_exact(n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("WebSocket closed")
            buf.extend(chunk)
        return bytes(buf)

    while True:
        b1, b2 = _recv_exact(2)
        opcode = b1 & 0x0F
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", _recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", _recv_exact(8))[0]
        mask = _recv_exact(4) if (b2 & 0x80) else b""
        data = _recv_exact(length)
        if mask:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if opcode == 0x8:
            raise EOFError("WebSocket close frame")
        if opcode == 0x9:  # ping -> pong
            sock.sendall(bytes([0x8A, 0x80]) + b"\x00\x00\x00\x00")
            continue
        if opcode in (0x1, 0x2, 0x0):
            return data.decode("utf-8", errors="replace")


def _cdp_session_eval(ws_url: str, commands: List[Dict[str, Any]], *, timeout: float = 15.0) -> List[Dict[str, Any]]:
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = int(parsed.port or 9222)
    path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    results: List[Dict[str, Any]] = []
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        hs = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(hs.encode("ascii"))
        banner = b""
        while b"\r\n\r\n" not in banner:
            chunk = sock.recv(4096)
            if not chunk:
                break
            banner += chunk
        if b" 101 " not in banner:
            raise RuntimeError(f"CDP handshake failed: {banner[:120]!r}")

        def _rpc(method: str, params: Dict[str, Any], msg_id: int) -> Dict[str, Any]:
            send_masked(sock, json.dumps({"id": msg_id, "method": method, "params": params}))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                msg = json.loads(_ws_read_frame(sock))
                if msg.get("id") == msg_id:
                    return msg
            raise TimeoutError(f"CDP timeout waiting for {method}")

        _rpc("Page.enable", {}, 1)
        _rpc("Runtime.enable", {}, 2)
        next_id = 3
        for idx, cmd in enumerate(commands):
            act = str(cmd.get("action") or "eval").lower()
            step_id = str(cmd.get("id") or f"browser-step-{idx + 1}")
            if act == "navigate":
                target_u = str(cmd.get("url") or "about:blank")
                _rpc("Page.navigate", {"url": target_u}, next_id)
                next_id += 1
                time.sleep(float(cmd.get("wait_seconds") or 1.2))
                chk = _rpc("Runtime.evaluate", {"expression": "({readyState: document.readyState, title: document.title, href: location.href})", "returnByValue": True}, next_id)
                next_id += 1
                val = ((chk.get("result") or {}).get("result") or {}).get("value") or {}
                results.append({"id": step_id, "action": "navigate", "status": "passed", "result": val})
            elif act == "click":
                sel = json.dumps(str(cmd.get("selector") or ""))
                js = f"(() => {{ const el = document.querySelector({sel}); if (!el) return {{found:false}}; el.click(); return {{found:true, text:(el.textContent||'').trim()}}; }})()"
                chk = _rpc("Runtime.evaluate", {"expression": js, "returnByValue": True}, next_id)
                next_id += 1
                time.sleep(float(cmd.get("wait_seconds") or 0.4))
                val = ((chk.get("result") or {}).get("result") or {}).get("value") or {}
                ok = bool(val.get("found"))
                results.append({"id": step_id, "action": "click", "selector": cmd.get("selector"), "status": "passed" if ok else "failed", "result": val})
            elif act == "fill":
                sel = json.dumps(str(cmd.get("selector") or ""))
                val_js = json.dumps(str(cmd.get("value") or ""))
                js = f"(() => {{ const el = document.querySelector({sel}); if (!el) return {{found:false}}; el.focus(); el.value = {val_js}; el.dispatchEvent(new Event('input', {{bubbles:true}})); return {{found:true}}; }})()"
                chk = _rpc("Runtime.evaluate", {"expression": js, "returnByValue": True}, next_id)
                next_id += 1
                val = ((chk.get("result") or {}).get("result") or {}).get("value") or {}
                ok = bool(val.get("found"))
                results.append({"id": step_id, "action": "fill", "selector": cmd.get("selector"), "status": "passed" if ok else "failed", "result": val})
            elif act == "wait":
                time.sleep(max(0.05, min(10.0, float(cmd.get("seconds") or 0.5))))
                results.append({"id": step_id, "action": "wait", "status": "passed"})
            else:
                js = str(cmd.get("js") or "document.title")
                chk = _rpc("Runtime.evaluate", {"expression": js, "returnByValue": True}, next_id)
                next_id += 1
                val = ((chk.get("result") or {}).get("result") or {}).get("value")
                results.append({"id": step_id, "action": "eval", "status": "passed", "result": _redact_obj(val)})
    return results


def _find_browser_binary(explicit: Optional[str] = None) -> Optional[str]:
    if explicit and Path(explicit).is_file():
        return explicit
    for cand in ("google-chrome", "chromium", "chromium-browser", "/snap/bin/chromium"):
        found = shutil.which(cand) or (cand if Path(cand).is_file() else None)
        if found:
            return found
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def execute_browser_scenario_cdp(
    url: str,
    *,
    steps: Optional[List[Dict[str, Any]]] = None,
    title: str = "",
    scenario_id: str = "",
    cdp_port: int = 0,
    headless: bool = True,
    display: Optional[str] = None,
    save_portal: bool = False,
    api_base: Optional[str] = None,
    vm_name: str = "default",
    browser_bin: Optional[str] = None,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Execute a live Chromium/Chrome CDP scenario against `url` and optionally save to `/v1/runs`."""
    eff_port = int(cdp_port) if cdp_port > 0 else _free_port()
    proc: Optional[subprocess.Popen[Any]] = None
    tmp_profile: Optional[tempfile.TemporaryDirectory[str]] = None
    try:
        if cdp_port <= 0:
            bin_path = _find_browser_binary(browser_bin)
            if not bin_path:
                raise FileNotFoundError("No Chromium/Chrome binary found for CDP browser scenario execution")
            tmp_profile = tempfile.TemporaryDirectory(prefix="cotutorial-cdp-", ignore_cleanup_errors=True)
            cmd = [
                bin_path,
                f"--remote-debugging-port={eff_port}",
                f"--user-data-dir={tmp_profile.name}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-gpu",
                "--no-sandbox",
            ]
            if headless:
                cmd.append("--headless=new")
            cmd.append("about:blank")
            env = dict(os.environ)
            if display:
                env["DISPLAY"] = display
            proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

        ws_url = ""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{eff_port}/json/list", timeout=1.5) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                page = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                if page:
                    ws_url = str(page["webSocketDebuggerUrl"])
                    break
            except Exception:
                time.sleep(0.25)
        if not ws_url:
            raise RuntimeError(f"CDP endpoint not ready on 127.0.0.1:{eff_port}")

        scenario_cmds = list(steps or [])
        if not scenario_cmds or str(scenario_cmds[0].get("action") or "").lower() != "navigate":
            scenario_cmds.insert(0, {"id": "open-url", "action": "navigate", "url": url, "wait_seconds": 1.2})

        step_outcomes = _cdp_session_eval(ws_url, scenario_cmds, timeout=timeout)
        all_ok = all(r.get("status") == "passed" for r in step_outcomes)
        eff_scenario = scenario_id or "browser-scenario-cdp"
        eff_title = title or f"Browser Scenario ({urllib.parse.urlparse(url).netloc or url})"
        run_id = f"run_{eff_scenario}_{secrets.token_hex(4)}"

        tutorial_doc = {
            "schema": "cotutorial.tutorial/v1",
            "id": eff_scenario,
            "scenario_id": eff_scenario,
            "title": eff_title,
            "summary": redact_secrets(f"Executed Chromium CDP browser scenario against {url} ({len(step_outcomes)} steps)."),
            "steps": [
                {
                    "id": str(o["id"]),
                    "title": f"{o['action']}: {o.get('selector') or (url if o['action'] == 'navigate' else o['id'])}",
                    "actor": "machine",
                    "kind": "read" if o["action"] in {"eval", "wait"} else "write",
                    "description": f"Browser CDP action {o['action']}",
                    "actions": [{"uri": f"browser://cdp/page/{o['action']}", "payload": {"url": redact_secrets(url)}}],
                }
                for o in step_outcomes
            ],
        }
        step_results = {str(o["id"]): {"status": o["status"], "result": o.get("result")} for o in step_outcomes}
        run_state = {
            "run_id": run_id,
            "tutorial_id": eff_scenario,
            "overall_status": "completed" if all_ok else "failed",
            "step_results": step_results,
        }
        uribus_ev = [
            {
                "kind": "log",
                "uri": f"browser://cdp/page/{o['action']}",
                "status": "succeeded" if o["status"] == "passed" else "failed",
                "summary": f"{o['id']} -> {o['status']}",
            }
            for o in step_outcomes
        ]
        out: Dict[str, Any] = {
            "schema": "cotutorial.browser-scenario-result/v1",
            "ok": all_ok,
            "executed": True,
            "run_id": run_id,
            "scenario_id": eff_scenario,
            "title": eff_title,
            "overall_status": run_state["overall_status"],
            "cdp_port": eff_port,
            "headless": headless,
            "steps": step_outcomes,
            "tutorial": tutorial_doc,
        }
        if save_portal:
            out["portal_sync"] = save_executed_run_to_portal(
                tutorial_doc,
                run_state=run_state,
                api_base=api_base,
                status="executed" if all_ok else "failed",
                source="browser-scenario",
                vm_name=vm_name,
                reusable=True,
                uribus_events=uribus_ev,
            )
        return out
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except Exception:
                proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    proc.kill()
        if tmp_profile is not None:
            shutil.rmtree(tmp_profile.name, ignore_errors=True)
