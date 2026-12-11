"""Twinerd VM + noVNC + TellMesh + Embedded Browser Guide + OQLLM Vision/KVM Connector Bridge."""

from __future__ import annotations

import html
import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from cotutorial import redact_secrets
from cotutorial.auth import (
    build_tellmesh_permission_url,
    build_tellmesh_twinerd_connect_url,
    verify_twinerd_grant,
)
from cotutorial.models import KvmDemoAction, Tutorial, TutorialRun, TwinerdTarget
from cotutorial.oqllm_bridge import plan_kvm_demo_actions, resolve_oqllm_base, resolve_oqllm_token


def find_twinerd_mcp_bin(explicit: Optional[str] = None) -> Optional[str]:
    candidates = [
        explicit or "",
        os.environ.get("COTUTORIAL_TWINERD_MCP_BIN", ""),
        shutil.which("twinerd-mcp") or "",
        str(Path.home() / ".venv" / "bin" / "twinerd-mcp"),
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(Path(cand))
    return None


def kvm_connector_available() -> bool:
    if importlib.util.find_spec("urirun_connector_kvm") is not None:
        return True
    return (Path.home() / "github" / "urirun-connectors" / "urirun-connector-kvm" / "urirun_connector_kvm").is_dir()


class TwinerdMcpClient:
    """Zero-dependency NDJSON stdio MCP client talking directly to `twinerd-mcp`."""

    def __init__(self, binary: Optional[str] = None, timeout: float = 15.0) -> None:
        self.binary = find_twinerd_mcp_bin(binary)
        self.timeout = timeout
        self._proc: Optional[subprocess.Popen[str]] = None
        self._next_id = 1

    def __enter__(self) -> "TwinerdMcpClient":
        self.connect()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()

    def connect(self) -> Dict[str, Any]:
        if not self.binary:
            raise FileNotFoundError("twinerd-mcp binary not found")
        self._proc = subprocess.Popen(
            [self.binary],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        init = self._rpc(
            "initialize",
            {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "cotutorial", "version": "0.2.0"}},
        )
        self._notify("notifications/initialized", {})
        return init

    def _send(self, payload: Dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _notify(self, method: str, params: Dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        assert self._proc is not None and self._proc.stdout is not None
        while True:
            line = self._proc.stdout.readline()
            if not line:
                stderr = self._proc.stderr.read() if self._proc.stderr else ""
                raise RuntimeError(f"twinerd-mcp closed stdout unexpectedly: {redact_secrets(stderr[:300])}")
            line = line.strip()
            if not line.startswith("{"):
                continue
            msg = json.loads(line)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"twinerd-mcp error: {msg['error']}")
                return msg.get("result") or {}

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        result = self._rpc("tools/call", {"name": name, "arguments": arguments or {}})
        sc = result.get("structuredContent")
        content = result.get("content") or []
        images: List[Dict[str, str]] = []
        texts: List[str] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "image" and item.get("data"):
                images.append({"data": str(item["data"]), "mimeType": str(item.get("mimeType") or "image/png")})
            elif item.get("type") == "text" and item.get("text"):
                texts.append(str(item["text"]))
        parsed: Any = None
        if isinstance(sc, dict) and "result" in sc:
            parsed = sc["result"]
        elif texts:
            try:
                parsed = json.loads(texts[0])
            except Exception:
                parsed = texts[0]
        return {"tool": name, "data": parsed, "texts": texts, "images": images, "isError": bool(result.get("isError"))}

    def close(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None


def discover_twinerd_targets(
    *,
    oqllm_base: Optional[str] = None,
    oqllm_token: Optional[str] = None,
    mcp_bin: Optional[str] = None,
    mcp_client: Optional[TwinerdMcpClient] = None,
) -> Dict[str, Any]:
    """Discover Twinerd VM + noVNC targets across live TellMesh/OQLLM mesh and local `twinerd-mcp`."""
    targets: List[TwinerdTarget] = []
    seen_urls: set[str] = set()
    mcp_health: Dict[str, Any] = {}

    base = (oqllm_base or resolve_oqllm_base()).rstrip("/")
    tok = oqllm_token if oqllm_token is not None else resolve_oqllm_token()
    if tok:
        try:
            req = urllib.request.Request(
                f"{base}/v1/mesh/resources",
                headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                mesh_doc = json.loads(resp.read().decode("utf-8"))
            for item in mesh_doc.get("resources") or mesh_doc.get("data") or []:
                if not isinstance(item, dict):
                    continue
                kind = str(item.get("kind") or item.get("group") or "").lower()
                uri = str(item.get("operation_uri") or "")
                svc = str(item.get("novnc_url") or item.get("service_url") or "")
                if any(k in (kind + uri + svc).lower() for k in ("twinerd", "novnc", "6080", "/vm")):
                    dev = str(item.get("device_id") or item.get("id") or "twinerd-vm")
                    if svc:
                        seen_urls.add(svc)
                    targets.append(
                        TwinerdTarget(
                            target_id=dev,
                            source="tellmesh-mesh",
                            novnc_url=svc,
                            operation_uri=uri or f"proc://device/{dev}/twinerd/*",
                        )
                    )
        except Exception:
            pass

    if mcp_client is not None or find_twinerd_mcp_bin(mcp_bin):
        own_client = mcp_client is None
        client = mcp_client or TwinerdMcpClient(binary=mcp_bin)
        try:
            if own_client:
                client.connect()
            h_res = client.call_tool("twinerd_health")
            if isinstance(h_res.get("data"), dict):
                mcp_health = h_res["data"]
            t_res = client.call_tool("targets_list")
            raw_list = t_res.get("data")
            items = [raw_list] if isinstance(raw_list, dict) else (raw_list if isinstance(raw_list, list) else [])
            for row in items:
                if not isinstance(row, dict):
                    continue
                url = str(row.get("novnc_url") or "")
                if url:
                    seen_urls.add(url)
                targets.append(
                    TwinerdTarget(
                        target_id=str(row.get("target_id") or "default"),
                        source="twinerd-mcp",
                        display=str(row.get("display") or ":101"),
                        novnc_url=url,
                        resolution=str(row.get("resolution") or "1024x768"),
                        operation_uri=f"proc://device/{row.get('target_id') or 'default'}/twinerd/*",
                        kasm_available=bool((mcp_health.get("environment") or {}).get("kasm_available")),
                    )
                )
        except Exception as exc:
            mcp_health = {"status": "error", "error": str(exc)}
        finally:
            if own_client:
                client.close()

    fallback_novnc = os.environ.get("COTUTORIAL_NOVNC_URL", "").strip()
    if fallback_novnc and fallback_novnc not in seen_urls:
        seen_urls.add(fallback_novnc)
        targets.append(TwinerdTarget(target_id="env-novnc", source="loopback-novnc", novnc_url=fallback_novnc))

    for t in _probe_loopback_novnc_ports(seen_urls=seen_urls):
        targets.append(t)

    return {
        "schema": "cotutorial.twinerd-status/v1",
        "available": bool(targets),
        "twinerd_mcp_bin": find_twinerd_mcp_bin(mcp_bin),
        "kvm_connector_available": kvm_connector_available(),
        "tellmesh_connect_url": build_tellmesh_twinerd_connect_url(),
        "mcp_health": mcp_health,
        "targets": [t.to_dict() for t in targets],
    }


def _probe_loopback_novnc_ports(
    ports: tuple[int, ...] = (56791, 6080, 58555, 6098),
    *,
    seen_urls: Optional[set[str]] = None,
) -> List[TwinerdTarget]:
    """Probe active local noVNC HTTP endpoints on loopback so `cotutorial twinerd status` sees live VMs."""
    found: List[TwinerdTarget] = []
    seen = seen_urls if seen_urls is not None else set()
    for port in ports:
        url = f"http://127.0.0.1:{port}/vnc.html?autoconnect=true&resize=scale"
        if url in seen:
            continue
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/vnc.html", method="HEAD")
            with urllib.request.urlopen(req, timeout=0.4) as resp:
                if int(getattr(resp, "status", 200)) == 200:
                    seen.add(url)
                    found.append(TwinerdTarget(target_id=f"loopback-{port}", source="loopback-novnc", novnc_url=url))
        except Exception:
            continue
    return found


def render_browser_guide_html(
    tutorial: Tutorial,
    run: Optional[TutorialRun] = None,
    *,
    current_step_index: int = 0,
    kvm_actions: Optional[List[KvmDemoAction]] = None,
    novnc_url: str = "",
) -> str:
    """Render an interactive HTML5 Co-Tutorial Step Guide for Twinerd's embedded browser."""
    results = run.step_results if run else {}
    action_by_step: Dict[str, List[KvmDemoAction]] = {}
    for act in kvm_actions or []:
        action_by_step.setdefault(act.step_id, []).append(act)

    cards: List[str] = []
    for idx, step in enumerate(tutorial.steps):
        st = str((results.get(step.id) or {}).get("status") or step.status)
        active_cls = " active" if idx == current_step_index else ""
        actor_cls = "human" if step.actor == "human" else "machine"
        bang_html = "".join(
            f'<div class="bang"><code>!{html.escape(item)}</code></div>'
            for item in [*step.bang_links, *step.bang_commands]
        )
        kvm_html = "".join(
            f'<div class="kvm-step"><strong>KVM</strong> <code>{html.escape(a.kvm_uri)}</code> '
            f'via <code>{html.escape(a.mcp_tool)}</code> — {html.escape(a.description)}'
            f'{" <span class=badge-human>PAUSE HUMAN</span>" if a.human_only else ""}</div>'
            for a in action_by_step.get(step.id, [])
        )
        cards.append(
            f'<section class="step {actor_cls}{active_cls}" id="step-{html.escape(step.id)}">'
            f'<div class="step-head"><span>{idx + 1}. {html.escape(step.title)}</span>'
            f'<span class="pill">{html.escape(step.actor)}/{html.escape(step.kind)} · {html.escape(st)}</span></div>'
            f'<p>{html.escape(step.description)}</p>{bang_html}{kvm_html}</section>'
        )

    novnc_banner = (
        f'<div class="meta">Live noVNC: <a href="{html.escape(novnc_url)}">{html.escape(novnc_url)}</a></div>'
        if novnc_url else ""
    )
    return f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>cotutorial VM Guide — {html.escape(tutorial.title)}</title>
<style>
body{{margin:0;padding:18px;font-family:system-ui,sans-serif;background:#0b1020;color:#e8eefc;line-height:1.45}}
.wrap{{max-width:860px;margin:0 auto;display:grid;gap:12px}}
.head,.step{{background:#131a2e;border:1px solid #253052;border-radius:10px;padding:14px}}
.step.active{{box-shadow:0 0 0 2px #4f8cff}}
.step.human{{border-left:4px solid #f59e0b}}
.step.machine{{border-left:4px solid #22c55e}}
.step-head{{display:flex;justify-content:space-between;gap:8px;font-weight:700}}
.pill{{font-size:12px;background:#1d2846;padding:2px 8px;border-radius:999px;color:#9fc2ff}}
.bang,.kvm-step{{margin-top:6px;padding:6px 8px;background:#0a0e1a;border:1px solid #243050;border-radius:6px;font-size:13px}}
.badge-human{{color:#fbbf24;font-weight:700}}
a{{color:#7cb0ff}}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <h1 style="margin:0 0 6px">{html.escape(tutorial.title)}</h1>
    <div>{html.escape(tutorial.summary)}</div>
    {novnc_banner}
    <div style="margin-top:6px;font-size:12px;color:#9aa7c7">Schema: {html.escape(tutorial.schema)} · Plan SHA-256: <code>{html.escape(tutorial.plan_hash[:16])}</code></div>
  </div>
  {"".join(cards)}
</div>
</body>
</html>
"""


def _default_guide_dir() -> Path:
    custom = os.environ.get("COTUTORIAL_RUNS_DIR")
    base = Path(custom).expanduser() if custom else (Path.home() / ".config" / "cotutorial" / "runs")
    out = base / "guides"
    out.mkdir(parents=True, exist_ok=True)
    return out


def execute_kvm_route(
    action: KvmDemoAction,
    *,
    connector: str = "twinerd",
    target_id: str = "default",
    mcp_client: Optional[TwinerdMcpClient] = None,
    kvm_executor: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Execute one bounded non-human KVM/desktop action via `twinerd-mcp` or `urirun-connector-kvm`."""
    if action.human_only:
        raise PermissionError(f"Refusing to automate human-only boundary action for step {action.step_id}")

    if connector == "kvm":
        if kvm_executor is not None:
            return kvm_executor(action.kvm_uri, action.parameters)
        if kvm_connector_available():
            from urirun_connector_kvm import execute_uri  # type: ignore
            return execute_uri(action.kvm_uri, action.parameters)
        connector = "twinerd"

    if mcp_client is None:
        raise RuntimeError("TwinerdMcpClient required when connector='twinerd'")

    if action.mcp_tool in ("desktop_click", "text_insert", "keyboard_press", "desktop_scroll"):
        return mcp_client.call_tool(
            "desktop_guarded_action",
            {
                "target_id": target_id,
                "action_type": action.mcp_tool,
                "parameters": action.parameters,
                "max_staleness_ms": 2000,
            },
        )
    params = dict(action.parameters)
    if action.mcp_tool in ("desktop_notify", "desktop_observe", "app_launch"):
        params.setdefault("target_id", target_id)
    return mcp_client.call_tool(action.mcp_tool, params)


def run_twinerd_guide(
    tutorial: Tutorial,
    *,
    target_id: str = "default",
    open_browser: bool = True,
    use_kasm: bool = False,
    educational: bool = False,
    mcp_client: Optional[TwinerdMcpClient] = None,
) -> Dict[str, Any]:
    """Stage HTML guide into Twinerd VM noVNC, send live OSD toast, and open in embedded VM browser."""
    run_id = f"guide_{tutorial.id}_{secrets.token_hex(4)}"
    own_client = mcp_client is None
    client = mcp_client or TwinerdMcpClient()
    novnc_url = ""
    session_id = ""
    osd_sent = False
    browser_launched = False
    kasm_staged = False
    target_meta: Dict[str, Any] = {}

    try:
        if own_client:
            client.connect()
        if educational:
            edu = client.call_tool("educational_session_start", {"lesson_id": tutorial.id, "session_name": f"cotutorial-{tutorial.id}"})
            if isinstance(edu.get("data"), dict):
                session_id = str(edu["data"].get("session_id") or "")
                novnc_url = str(edu["data"].get("novnc_url") or "")
        elif use_kasm:
            kasm = client.call_tool("kasm_workspace_create", {"name": f"cotutorial-{tutorial.id}"})
            if isinstance(kasm.get("data"), dict):
                session_id = str(kasm["data"].get("session_id") or "")
                novnc_url = str(kasm["data"].get("novnc_url") or "")

        t_res = client.call_tool("targets_list")
        if isinstance(t_res.get("data"), dict):
            target_meta = t_res["data"]
            novnc_url = novnc_url or str(target_meta.get("novnc_url") or "")
        elif isinstance(t_res.get("data"), list) and t_res["data"]:
            first = next((x for x in t_res["data"] if x.get("target_id") == target_id), t_res["data"][0])
            target_meta = first
            novnc_url = novnc_url or str(first.get("novnc_url") or "")

        guide_html = render_browser_guide_html(tutorial, current_step_index=0, novnc_url=novnc_url)
        guide_path = _default_guide_dir() / f"{run_id}.html"
        guide_path.write_text(guide_html, encoding="utf-8")

        if session_id and use_kasm:
            import base64
            client.call_tool(
                "kasm_stage_file",
                {"session_id": session_id, "filename": "cotutorial-guide.html", "content_b64": base64.b64encode(guide_html.encode("utf-8")).decode("ascii")},
            )
            kasm_staged = True

        first_step = tutorial.steps[0]
        client.call_tool(
            "desktop_notify",
            {"target_id": target_id, "title": f"Co-Tutorial: {tutorial.id}", "message": f"Krok 1/{len(tutorial.steps)}: {first_step.title}", "timeout_ms": 6000},
        )
        osd_sent = True

        if open_browser:
            launch_res = client.call_tool("app_launch", {"target_id": target_id, "command": f"xdg-open file://{guide_path}"})
            browser_launched = not launch_res.get("isError", False)
    finally:
        if own_client:
            client.close()

    return {
        "schema": "cotutorial.twinerd-guide/v1",
        "run_id": run_id,
        "tutorial_id": tutorial.id,
        "target_id": target_id,
        "novnc_url": novnc_url,
        "session_id": session_id or None,
        "guide_html_path": str(guide_path),
        "osd_sent": osd_sent,
        "browser_launched": browser_launched,
        "kasm_staged": kasm_staged,
        "tellmesh_connect_url": build_tellmesh_twinerd_connect_url(),
        "bang_links": [u for u in (novnc_url, build_tellmesh_twinerd_connect_url()) if u],
    }


def run_twinerd_demo(
    tutorial: Tutorial,
    *,
    target_id: str = "default",
    connector: str = "twinerd",
    grant_receipt: Optional[str] = None,
    authorize_input: bool = False,
    dry_run: bool = True,
    use_llm: bool = True,
    require_grant: bool = False,
    mcp_client: Optional[TwinerdMcpClient] = None,
    kvm_executor: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Observe Twinerd VM frame, plan KVM actions via OQLLM Vision/POA, and optionally execute AI demo cleanly."""
    own_client = mcp_client is None
    client = mcp_client or TwinerdMcpClient()
    novnc_url = ""
    frame_b64 = ""
    planned: List[KvmDemoAction] = []
    executed: List[Dict[str, Any]] = []
    paused_step: Optional[str] = None
    control_held = False

    try:
        if own_client:
            client.connect()
        t_res = client.call_tool("targets_list")
        if isinstance(t_res.get("data"), dict):
            novnc_url = str(t_res["data"].get("novnc_url") or "")
        elif isinstance(t_res.get("data"), list) and t_res["data"]:
            novnc_url = str(t_res["data"][0].get("novnc_url") or "")

        obs = client.call_tool("desktop_observe", {"target_id": target_id})
        if obs.get("images"):
            frame_b64 = obs["images"][0]["data"]

        for step in tutorial.steps:
            planned.extend(
                plan_kvm_demo_actions(step, screenshot_b64=frame_b64 or None, novnc_url=novnc_url, use_llm=use_llm)
            )

        if authorize_input and not dry_run:
            if grant_receipt or require_grant:
                if not grant_receipt:
                    raise PermissionError("Missing TellMesh tmrcpt1. grant receipt for live Twinerd KVM control")
                verify_twinerd_grant(grant_receipt, device_id=target_id)
            client.call_tool("control_acquire", {"target_id": target_id, "client_id": "cotutorial-ai-demo", "timeout": 120})
            control_held = True
            for act in planned:
                if act.human_only:
                    paused_step = act.step_id
                    client.call_tool(
                        "desktop_notify",
                        {"target_id": target_id, "title": "Twoja kolej (Human Boundary)", "message": act.description[:160]},
                    )
                    break
                res = execute_kvm_route(act, connector=connector, target_id=target_id, mcp_client=client, kvm_executor=kvm_executor)
                executed.append({"step_id": act.step_id, "kvm_uri": act.kvm_uri, "mcp_tool": act.mcp_tool, "ok": not res.get("isError", False)})
            client.call_tool("desktop_observe", {"target_id": target_id})
            status = "awaiting_human" if paused_step else "completed"
        else:
            status = "preview_ready"
    finally:
        if control_held:
            try:
                client.call_tool("control_release", {"target_id": target_id, "client_id": "cotutorial-ai-demo"})
            except Exception:
                pass
        if own_client:
            client.close()

    grant_url = build_tellmesh_permission_url(f"proc://device/{target_id}/twinerd/demo", effect="exec", reason=f"AI KVM demo: {tutorial.id}")
    return {
        "schema": "cotutorial.twinerd-demo/v1",
        "tutorial_id": tutorial.id,
        "target_id": target_id,
        "connector": connector,
        "status": status,
        "novnc_url": novnc_url,
        "captured_frame_bytes": len(frame_b64),
        "paused_at_step": paused_step,
        "planned_actions": [a.to_dict() for a in planned],
        "executed_actions": executed,
        "tellmesh_grant_url": grant_url,
        "bang_links": [u for u in (novnc_url, grant_url) if u],
        "bang_commands": [f"cotutorial twinerd demo {tutorial.id} --yes --grant <tmrcpt1...>"],
    }


def _resolve_vm_chrome_binary() -> str:
    for cand in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(cand)
        if found:
            return found
    return "google-chrome"


def _resolve_vm_snapshot_dir(vm: str, snapshot_dir: Optional[str] = None) -> Path:
    if snapshot_dir:
        return Path(snapshot_dir).expanduser()
    base = Path.home() / ".local" / "share" / "twinerd" / "vms" / vm / "home"
    if base.is_dir():
        snaps = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
        if snaps:
            return snaps[0]
    return base


def _resolve_vm_target_meta(vm: str, display: Optional[str]) -> tuple[str, str, str]:
    resolved_display = display or ":101"
    resolved_novnc_url = ""
    resolved_cdp_url = ""
    try:
        targets = discover_twinerd_targets().get("targets") or []
    except Exception:
        targets = []
    chosen: Optional[Dict[str, Any]] = None
    for t in targets:
        if not isinstance(t, dict):
            continue
        if str(t.get("target_id") or "") == vm or (display and str(t.get("display") or "") == display):
            chosen = t
            break
    if chosen is None and targets:
        chosen = targets[0] if isinstance(targets[0], dict) else None
    if chosen is not None:
        if not display and chosen.get("display"):
            resolved_display = str(chosen["display"])
        if chosen.get("novnc_url"):
            resolved_novnc_url = str(chosen["novnc_url"])
        if chosen.get("cdp_url"):
            resolved_cdp_url = str(chosen["cdp_url"]).rstrip("/")
    return resolved_display, resolved_novnc_url, resolved_cdp_url


def _resolve_vm_cdp_candidates(
    host: str,
    cdp_port: int,
    *,
    proxy_url: str = "",
    target_cdp_url: str = "",
    snap: Optional[Path] = None,
) -> List[str]:
    candidates: List[str] = []
    for raw in (proxy_url.rstrip("/"), target_cdp_url.rstrip("/"), f"http://{host}:{int(cdp_port)}"):
        if raw and raw not in candidates:
            candidates.append(raw)
    if snap is not None:
        active_port_path = snap / "DevToolsActivePort"
        if active_port_path.is_file():
            try:
                first = active_port_path.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0].strip()
                if first.isdigit():
                    alt = f"http://{host}:{int(first)}"
                    if alt not in candidates:
                        candidates.append(alt)
            except Exception:
                pass
    return candidates


def _url_origin(value: str) -> str:
    """`scheme://host[:port]` of a URL, or an empty string when it has no origin (about:blank)."""
    parsed = urllib.parse.urlparse((value or "").strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _same_origin(left: str, right: str) -> bool:
    return bool(left) and bool(right) and _url_origin(left) == _url_origin(right)


def _inspect_open_targets(cdp_url: str, requested_origin: str) -> tuple[List[str], bool]:
    """Read /json/list and say whether a page on the requested origin is open.

    CDP answering on a port proves an endpoint is alive, not that this call opened the page it asked
    for: an older browser instance can hold both the port and the profile and ignore the new launch.
    """
    base = cdp_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/json/list", timeout=1.0) as resp:
            if int(getattr(resp, "status", 200)) != 200:
                return [], False
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return [], False
    if not isinstance(payload, list):
        return [], False
    targets = [
        str(item.get("url"))[:200]
        for item in payload
        if isinstance(item, dict) and item.get("type") == "page" and item.get("url")
    ]
    if not requested_origin:
        # `about:blank` and friends: any open page satisfies the request.
        return targets, bool(targets)
    return targets, any(_same_origin(target, requested_origin) for target in targets)

def launch_vm_browser_with_cdp(
    *,
    vm: str = "default",
    snapshot_dir: Optional[str] = None,
    url: str = "about:blank",
    cdp_port: int = 9222,
    cdp_host: Optional[str] = None,
    cdp_proxy_url: Optional[str] = None,
    display: Optional[str] = None,
    execute: bool = False,
) -> Dict[str, Any]:
    """Build or run Chrome launch with `--remote-debugging-port` on a cloned Twinerd VM profile for CDP control."""
    import shlex
    import time

    snap = _resolve_vm_snapshot_dir(vm, snapshot_dir)
    resolved_display, resolved_novnc_url, target_cdp_url = _resolve_vm_target_meta(vm, display)
    eff_host = (cdp_host or os.environ.get("COTUTORIAL_CDP_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    eff_proxy = (cdp_proxy_url or os.environ.get("TWINERD_CDP_PROXY_URL") or "").strip().rstrip("/")
    chrome_bin = _resolve_vm_chrome_binary()
    argv = [
        chrome_bin,
        f"--user-data-dir={snap}",
        f"--remote-debugging-port={int(cdp_port)}",
        f"--remote-debugging-address={eff_host}",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        url,
    ]
    cmd_str = shlex.join(argv)
    cdp_url = eff_proxy or target_cdp_url or f"http://{eff_host}:{int(cdp_port)}"
    out: Dict[str, Any] = {
        "schema": "cotutorial.vm-browser-cdp/v1",
        "status": "planned",
        "vm": vm,
        "snapshot_dir": str(snap),
        "cdp_port": int(cdp_port),
        "cdp_url": cdp_url,
        "display": resolved_display,
        "novnc_url": resolved_novnc_url,
        "command": cmd_str,
    }
    if not execute:
        return out

    snap.mkdir(parents=True, exist_ok=True)
    for lock_name in ("SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort"):
        try:
            (snap / lock_name).unlink(missing_ok=True)
        except Exception:
            pass

    launched_via = "subprocess"
    app_launch_error: Optional[str] = None
    if find_twinerd_mcp_bin():
        try:
            with TwinerdMcpClient() as client:
                launch_res = client.call_tool("app_launch", {"command": cmd_str, "target_id": vm})
                if isinstance(launch_res, dict) and launch_res.get("isError"):
                    app_launch_error = str(launch_res.get("text") or launch_res.get("data") or "app_launch returned isError=true")
                else:
                    launched_via = "twinerd-mcp"
        except Exception as exc:
            app_launch_error = str(exc)

    if launched_via == "subprocess":
        env = dict(os.environ)
        env["DISPLAY"] = resolved_display
        subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    cdp_version: Any = None
    probed_urls: List[str] = []
    deadline = time.time() + 5.0
    while time.time() < deadline and cdp_version is None:
        for cand_url in _resolve_vm_cdp_candidates(eff_host, cdp_port, proxy_url=eff_proxy, target_cdp_url=target_cdp_url, snap=snap):
            if cand_url not in probed_urls:
                probed_urls.append(cand_url)
            try:
                with urllib.request.urlopen(f"{cand_url}/json/version", timeout=0.6) as resp:
                    if int(getattr(resp, "status", 200)) == 200:
                        cdp_version = json.loads(resp.read().decode("utf-8"))
                        cdp_url = cand_url
                        break
            except Exception:
                continue
        if cdp_version is None:
            time.sleep(0.25)

    active_port_path = snap / "DevToolsActivePort"
    devtools_active_port: Optional[str] = None
    if active_port_path.is_file():
        try:
            devtools_active_port = active_port_path.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0]
        except Exception:
            devtools_active_port = "unreadable"

    requested_origin = _url_origin(url)
    open_targets: List[str] = []
    requested_open = False
    if cdp_version:
        open_targets, requested_open = _inspect_open_targets(cdp_url, requested_origin)

    out["cdp_url"] = cdp_url
    out["launched_via"] = launched_via
    out["cdp_version"] = cdp_version
    out["requested_url"] = url
    out["requested_origin"] = requested_origin
    out["url_open"] = requested_open
    if not cdp_version:
        out["status"] = "launched_cdp_pending"
    elif requested_open:
        out["status"] = "ready"
    else:
        # An older instance can hold the port and the profile and ignore this launch, so CDP answers
        # while the page this call asked for was never opened. Reporting that as ready was the defect.
        out["status"] = "cdp_ready_target_missing"
    status = str(out["status"])
    cdp_base = cdp_url.rstrip("/")
    out["cdp_diagnostics"] = {
        "probed_urls": probed_urls,
        "open_targets": open_targets,
        "devtools_active_port": devtools_active_port,
        "app_launch_error": app_launch_error,
        "cdp_proxy_tunnel_cmd": f"ssh -N -L {int(cdp_port)}:127.0.0.1:{int(cdp_port)} <vm-host>",
        "fallback_uri": "browser://kvm/page/command/navigate",
        "next_action": (
            ""
            if status == "ready"
            else (
                f"curl -s -X PUT '{cdp_base}/json/new?{url}'"
                if status == "cdp_ready_target_missing"
                else f"open noVNC {resolved_novnc_url or resolved_display}"
            )
        ),
        "fallback_hint": (
            f"CDP ready on {cdp_url} and the requested page is open"
            if status == "ready"
            else (
                f"CDP answers on {cdp_url} but no page on {requested_origin or 'about:blank'} is open"
                if status == "cdp_ready_target_missing"
                else f"CDP unreachable on {cdp_url}; use browser://kvm/* or open noVNC {resolved_novnc_url or resolved_display}"
            )
        ),
    }
    return out

