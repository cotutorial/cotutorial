"""Twinerd VM + noVNC + TellMesh + Embedded Browser Guide + OQLLM Vision/KVM Connector Bridge."""

from __future__ import annotations

import html
import importlib.util
import json
import os
import secrets
import select
import time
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
from cotutorial.chrome_profile import clear_stale_locks, live_cdp_port
from cotutorial.mcp_outcome import decode_payload, mcp_outcome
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
        self._pending = bytearray()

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
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._pending.clear()
        try:
            init = self._rpc(
                "initialize",
                {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "cotutorial", "version": "0.2.0"}},
            )
            self._notify("notifications/initialized", {})
            return init
        except BaseException:
            self.close()
            raise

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
        deadline = time.monotonic() + self.timeout
        fd = self._proc.stdout.fileno()
        while True:
            # readline() can block forever on a partial NDJSON frame.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Twinerd MCP response deadline exceeded")
            if b"\n" not in self._pending:
                if not select.select([fd], [], [], remaining)[0]:
                    raise TimeoutError("Twinerd MCP response deadline exceeded")
                chunk = os.read(fd, 65536)
                if not chunk:
                    raise RuntimeError("Twinerd MCP closed before sending a response")
                self._pending.extend(chunk)
                if len(self._pending) > 32 * 1024 * 1024:
                    raise ValueError("Twinerd MCP response too large")
                continue
            raw, _, self._pending = self._pending.partition(b"\n")
            line = raw.decode("utf-8").strip()
            if not line.startswith("{"):
                continue
            msg = json.loads(line)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError("Twinerd MCP request failed")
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
        parsed = sc.get("result", sc) if isinstance(sc, dict) else sc
        if parsed is None and texts:
            parsed = texts[0]
        return {
            "tool": name, "data": decode_payload(parsed), "texts": texts, "images": images,
            "isError": result.get("isError", False), "structuredContent": sc, "content": content,
        }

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
                    self._proc.wait(timeout=3)
                except Exception:
                    pass
            if self._proc.stdout:
                self._proc.stdout.close()
            self._proc = None


def _target_rows(reply: Dict[str, Any]) -> List[Dict[str, Any]]:
    if mcp_outcome(reply, "targets_list") != "success":
        raise ValueError("Unconfirmed Twinerd target list")
    raw = reply.get("data")
    return raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []


def _target_id(row: Dict[str, Any]) -> str:
    ids = [row[k] for k in ("target_id", "id") if k in row]
    if not ids or not all(isinstance(v, str) and v and v == v.strip() and v == ids[0] for v in ids):
        return ""
    return ids[0]


def _target_display(row: Dict[str, Any]) -> str:
    details = row.get("details")
    nested = details.get("display") if isinstance(details, dict) else None
    direct = row.get("display")
    if direct and nested and direct != nested:
        raise ValueError("Conflicting Twinerd display metadata")
    return str(direct or nested or "")


def _require_target(rows: List[Dict[str, Any]], vm: str, display: Optional[str] = None) -> Dict[str, Any]:
    # A display number is not unique across devices. A display filter cannot
    # disambiguate duplicate VM IDs because MCP actions only carry the ID.
    matches = [row for row in rows if isinstance(row, dict) and vm in (row.get("id"), row.get("target_id"))]
    if not vm or len(matches) != 1 or _target_id(matches[0]) != vm:
        raise ValueError("Missing or ambiguous Twinerd target")
    actual_display = _target_display(matches[0])
    if display is not None and display != actual_display:
        raise ValueError("Twinerd target and display do not match")
    return matches[0]


def _read_unified_targets_registry() -> List[Dict[str, Any]]:
    """Read `$TWINERD_SESSION_REGISTRY_DIR` or `$XDG_RUNTIME_DIR/twinerd-sessions/targets.json`."""
    import socket
    import tempfile

    override = (os.environ.get("TWINERD_SESSION_REGISTRY_DIR") or "").strip()
    if override:
        reg_dir = Path(override)
    else:
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        reg_dir = (Path(runtime) if runtime else Path(tempfile.gettempdir())) / "twinerd-sessions"
    reg_path = reg_dir / "targets.json"
    try:
        if not reg_path.is_file():
            return []
        doc = json.loads(reg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw_targets = doc.get("targets") if isinstance(doc, dict) else None
    if not isinstance(raw_targets, dict):
        return []

    rows: List[Dict[str, Any]] = []
    for tid, entry in raw_targets.items():
        if not isinstance(entry, dict):
            continue
        ws_port = int(entry.get("ws_port") or 0)
        if ws_port > 0:
            try:
                with socket.create_connection(("127.0.0.1", ws_port), timeout=0.2):
                    pass
            except OSError:
                continue
        rows.append({"target_id": str(entry.get("target_id") or tid), **entry})
    return rows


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
    seen_ids: set[str] = set()
    mcp_health: Dict[str, Any] = {}

    for row in _read_unified_targets_registry():
        tid = _target_id(row)
        if not tid or tid in seen_ids:
            continue
        url = str(row.get("novnc_url") or "")
        relay_url = str(row.get("novnc_relay_url") or "")
        if url:
            seen_urls.add(url)
        seen_ids.add(tid)
        w = row.get("width")
        h = row.get("height")
        res_str = f"{int(w)}x{int(h)}" if w and h else str(row.get("resolution") or "1024x768")
        targets.append(
            TwinerdTarget(
                target_id=tid,
                source="targets-registry",
                display=_target_display(row),
                novnc_url=url,
                novnc_relay_url=relay_url,
                resolution=res_str,
                operation_uri=f"proc://device/{tid}/twinerd/*",
            )
        )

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
                    dev = str(item.get("device_id") or item.get("id") or "").strip()
                    if not dev or dev in seen_ids:
                        continue
                    if svc:
                        seen_urls.add(svc)
                    seen_ids.add(dev)
                    targets.append(
                        TwinerdTarget(
                            target_id=dev,
                            source="tellmesh-mesh",
                            display=_target_display(item),
                            novnc_url=svc,
                            novnc_relay_url=str(item.get("novnc_relay_url") or ""),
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
            for row in _target_rows(t_res):
                identity = _target_id(row)
                if not identity:
                    continue
                url = str(row.get("novnc_url") or "")
                relay_url = str(row.get("novnc_relay_url") or "")
                if identity in seen_ids:
                    for existing in targets:
                        if existing.target_id == identity:
                            if not existing.novnc_relay_url and relay_url:
                                existing.novnc_relay_url = relay_url
                            if not existing.novnc_url and url:
                                existing.novnc_url = url
                            existing.kasm_available = bool((mcp_health.get("environment") or {}).get("kasm_available"))
                    continue
                if url:
                    seen_urls.add(url)
                seen_ids.add(identity)
                targets.append(
                    TwinerdTarget(
                        target_id=identity,
                        source="twinerd-mcp",
                        display=_target_display(row),
                        novnc_url=url,
                        novnc_relay_url=relay_url,
                        resolution=str(row.get("resolution") or "1024x768"),
                        operation_uri=f"proc://device/{identity}/twinerd/*",
                        kasm_available=bool((mcp_health.get("environment") or {}).get("kasm_available")),
                    )
                )
        except Exception:
            targets = [row for row in targets if row.source != "twinerd-mcp"]
            mcp_health = {"status": "error", "error": "Twinerd inventory unavailable"}
        finally:
            if own_client:
                client.close()

    fallback_novnc = os.environ.get("COTUTORIAL_NOVNC_URL", "").strip()
    if fallback_novnc and fallback_novnc not in seen_urls:
        seen_urls.add(fallback_novnc)
        targets.append(TwinerdTarget(target_id="env-novnc", source="loopback-novnc", display="", novnc_url=fallback_novnc))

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
                    found.append(TwinerdTarget(target_id=f"loopback-{port}", source="loopback-novnc", display="", novnc_url=url))
        except Exception:
            continue
    return found


def _bound_guide_run(tutorial: Tutorial, run: Optional[TutorialRun]) -> Optional[TutorialRun]:
    from dataclasses import replace

    if (run and run.run_id and run.tutorial_id == tutorial.id
            and run.plan_hash == tutorial.plan_hash == replace(tutorial).compute_plan_hash()):
        return run
    return None


def render_browser_guide_html(
    tutorial: Tutorial,
    run: Optional[TutorialRun] = None,
    *,
    current_step_index: Optional[int] = None,
    saved_at: Optional[int] = None,
    scan_reason: str = "",
    kvm_actions: Optional[List[KvmDemoAction]] = None,
    novnc_url: str = "",
) -> str:
    """Static guide. Only a bound execution may supply observed outcomes."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    run = _bound_guide_run(tutorial, run)
    bound = run is not None
    results = run.step_results if bound else {}
    state = run.overall_status if bound else "UNKNOWN"
    observed = datetime.fromtimestamp(saved_at, timezone.utc) if saved_at is not None else now
    clock = observed.strftime("%Y-%m-%d %H:%M:%S UTC")
    label = "Zapis" if saved_at is not None else "Wygenerowano"
    binding = html.escape(run.run_id) if bound else "UNKNOWN"
    is_scan = bound and tutorial.generator == "google-scan/v1"
    details = ""
    names = {}
    if is_scan:
        names = {
            "completed": "Zakończono", "running": "W toku", "partial": "Niepełny odczyt",
            "awaiting_human": "Wymaga Twojego działania", "pending": "W kolejce",
            "not_scanned": "Nie odczytano", "blocked": "Wstrzymano",
        }
        finished = sum(row.get("status") == "completed" for row in results.values())
        details = f" · Ukończono {finished} z {len(tutorial.steps)} źródeł"
        if scan_reason in {"close_twinerd_browser", "sign_in_then_close_twinerd_chrome"}:
            details += "<br>Dokończ logowanie w Twinerd i zamknij okno Chrome. Uruchom skan ponownie."
        elif scan_reason and scan_reason != state:
            details += f"<br>{html.escape(scan_reason)}"
    if current_step_index is None:
        current_step_index = next((i for i, step in enumerate(tutorial.steps)
            if (results.get(step.id) or {}).get("status") not in
            {"completed", "passed", "skipped", "not_scanned"}), -1)
    action_by_step: Dict[str, List[KvmDemoAction]] = {}
    for act in kvm_actions or []:
        action_by_step.setdefault(act.step_id, []).append(act)

    cards: List[str] = []
    for idx, step in enumerate(tutorial.steps):
        result = results.get(step.id) or {}
        st = str(result.get("status") or ("pending" if bound else "UNKNOWN"))
        counts = ""
        if is_scan and st not in {"pending", "not_scanned"}:
            counts = '<div class="metrics">' + "".join(
                f"<span>{label_text} {html.escape(str(result[key]))}</span>"
                for key, label_text in (("pages", "Strony"), ("records", "Wpisy"),
                                        ("repeated", "Powtórzenia"), ("rejected", "Odrzucone"))
                if key in result
            ) + "</div>"
            if result.get("reason") and result["reason"] not in {st, "complete"}:
                counts += f'<div>{html.escape(str(result["reason"]))}</div>'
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
        badge = names.get(st, st) if is_scan else f"{step.actor}/{step.kind} · {st}"
        cards.append(
            f'<section class="step {actor_cls}{active_cls}" id="step-{html.escape(step.id)}">'
            f'<div class="step-head"><span>{idx + 1}. {html.escape(step.title)}</span>'
            f'<span class="pill">{html.escape(badge)}</span></div>'
            f'<p>{html.escape(step.description)}</p>{counts}{bang_html}{kvm_html}</section>'
        )

    novnc_banner = (
        f'<div class="meta">Live noVNC: <a href="{html.escape(novnc_url)}">{html.escape(novnc_url)}</a></div>'
        if novnc_url else ""
    )
    return f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>cotutorial VM Guide — {html.escape(tutorial.title)}</title>
<style>
body{{margin:0;padding:18px;font-family:system-ui,sans-serif;background:#0b1020;color:#e8eefc;line-height:1.45}}
.wrap{{max-width:860px;margin:0 auto;display:grid;gap:12px}}
.head,.step{{min-width:0;overflow-wrap:anywhere;background:#131a2e;border:1px solid #253052;border-radius:10px;padding:14px}}
.step.active{{box-shadow:0 0 0 2px #4f8cff}}
.step.human{{border-left:4px solid #f59e0b}}
.step.machine{{border-left:4px solid #22c55e}}
.step-head{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;font-weight:700}}
.pill{{font-size:12px;background:#1d2846;padding:2px 8px;border-radius:999px;color:#9fc2ff}}
.bang,.kvm-step{{margin-top:6px;padding:6px 8px;background:#0a0e1a;border:1px solid #243050;border-radius:6px;font-size:13px}}
.badge-human{{color:#fbbf24;font-weight:700}}
.meta{{font-size:13px;color:#b9d1fc}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:5px;font-size:13px}}
.metrics span{{padding:4px 8px;background:#0b1020;border-radius:4px;color:#c1d9ff}}
.step p{{margin:6px 0;color:#c0ccdf;font-size:14px}}
@media(max-width:520px){{body{{padding:10px}} h1{{font-size:22px}}}}
a{{color:#7cb0ff}}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <h1 style="margin:0 0 6px">{html.escape(tutorial.title)}</h1>
    <div>{html.escape(tutorial.summary)}</div>
    <p><strong>{html.escape(names.get(state, state))}</strong>{details}</p>
    <div class="meta">Migawka · {label} {clock} · Odświeżanie ręczne</div>
    <div class="meta">ID przebiegu <code>{binding}</code></div>
    {novnc_banner}
    <details class="meta"><summary>Plan przebiegu</summary>{html.escape(tutorial.schema)} · SHA-256 <code>{html.escape(tutorial.plan_hash)}</code></details>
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


def kvm_reply(result: Any) -> Dict[str, Any]:
    """Derive isError from the connector's declared outcome.

    The KVM connector never sets isError; it names the meaning of a result in
    ``outcome`` (success, degraded-backend, precondition-unmet, failed or
    contract-violation). Only ``success`` counts as success. Results without an
    ``outcome`` keep their MCP-style isError, and non-dict results are errors.
    """
    if not isinstance(result, dict):
        return {"isError": True, "outcome": "contract-violation", "texts": ["contract-violation"]}
    if "outcome" not in result:
        return result
    failed = result["outcome"] != "success"
    texts = result.get("texts") or ([str(result["outcome"])] if failed else [])
    return {**result, "isError": failed, "texts": texts}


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
            return kvm_reply(kvm_executor(action.kvm_uri, action.parameters))
        if kvm_connector_available():
            try:
                from urirun_connector_kvm import RouteRefused, execute_uri  # type: ignore
            except ImportError:
                pass  # a checkout without its runtime: fall back to Twinerd
            else:
                # The connector runs declared reads only; commands and undeclared
                # routes are refused before dispatch (allow_command stays False).
                try:
                    return kvm_reply(execute_uri(action.kvm_uri, action.parameters))
                except RouteRefused as exc:
                    return {"isError": True, "outcome": "refused", "code": exc.code, "texts": [exc.code]}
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
        if params.get("target_id", target_id) != target_id:
            raise ValueError("Action target conflicts with selected Twinerd VM")
        params["target_id"] = target_id
    return mcp_client.call_tool(action.mcp_tool, params)


def _check_result(reply: Dict[str, Any], tool: str) -> None:
    outcome = mcp_outcome(reply, tool)
    if outcome != "success":
        raise RuntimeError(f"Twinerd MCP {tool} returned {outcome}")


def _confirmed_call(client: TwinerdMcpClient, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    reply = client.call_tool(tool, arguments)
    _check_result(reply, tool)
    return reply


def run_twinerd_guide(
    tutorial: Tutorial,
    *,
    target_id: str = "default",
    open_browser: bool = True,
    use_kasm: bool = False,
    educational: bool = False,
    run: Optional[TutorialRun] = None,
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

    try:
        if own_client:
            client.connect()
        target_meta = _require_target(_target_rows(client.call_tool("targets_list")), target_id)
        if educational:
            edu = _confirmed_call(client, "educational_session_start", {"lesson_id": tutorial.id, "session_name": f"cotutorial-{tutorial.id}"})
            if isinstance(edu.get("data"), dict):
                session_id = str(edu["data"].get("session_id") or "")
                novnc_url = str(edu["data"].get("novnc_url") or "")
        elif use_kasm:
            kasm = _confirmed_call(client, "kasm_workspace_create", {"name": f"cotutorial-{tutorial.id}"})
            if isinstance(kasm.get("data"), dict):
                session_id = str(kasm["data"].get("session_id") or "")
                novnc_url = str(kasm["data"].get("novnc_url") or "")

        novnc_url = novnc_url or str(target_meta.get("novnc_url") or "")

        guide_html = render_browser_guide_html(tutorial, run, novnc_url=novnc_url)
        guide_path = _default_guide_dir() / f"{run_id}.html"
        guide_path.write_text(guide_html, encoding="utf-8")

        if session_id and use_kasm:
            import base64
            _confirmed_call(
                client,
                "kasm_stage_file",
                {"session_id": session_id, "filename": "cotutorial-guide.html", "content_b64": base64.b64encode(guide_html.encode("utf-8")).decode("ascii")},
            )
            kasm_staged = True

        observed_run = _bound_guide_run(tutorial, run)
        message = (f"Migawka · {observed_run.overall_status}" if observed_run else
                   f"Plan · {len(tutorial.steps)} kroków · stan UNKNOWN")
        _confirmed_call(
            client,
            "desktop_notify",
            {"target_id": target_id, "title": f"Co-Tutorial: {tutorial.id}", "message": message, "timeout_ms": 6000},
        )
        osd_sent = True

        if open_browser:
            _confirmed_call(client, "app_launch", {"target_id": target_id, "command": f"xdg-open file://{guide_path}"})
            browser_launched = True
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
        "source_run_id": observed_run.run_id if observed_run else None,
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
        target = _require_target(_target_rows(client.call_tool("targets_list")), target_id)
        novnc_url = str(target.get("novnc_url") or "")

        obs = _confirmed_call(client, "desktop_observe", {"target_id": target_id})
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
            _confirmed_call(client, "control_acquire", {"target_id": target_id, "client_id": "cotutorial-ai-demo", "timeout": 120})
            control_held = True
            for act in planned:
                if act.human_only:
                    paused_step = act.step_id
                    _confirmed_call(
                        client,
                        "desktop_notify",
                        {"target_id": target_id, "title": "Twoja kolej (Human Boundary)", "message": act.description[:160]},
                    )
                    break
                res = execute_kvm_route(act, connector=connector, target_id=target_id, mcp_client=client, kvm_executor=kvm_executor)
                if connector == "twinerd":
                    _check_result(res, act.mcp_tool)
                elif res.get("isError"):
                    raise RuntimeError(f"KVM route {act.kvm_uri} returned {res.get('outcome') or 'error'}")
                executed.append({"step_id": act.step_id, "kvm_uri": act.kvm_uri, "mcp_tool": act.mcp_tool, "ok": not res.get("isError", False)})
            _confirmed_call(client, "desktop_observe", {"target_id": target_id})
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
    chosen = _require_target(discover_twinerd_targets().get("targets") or [], vm, display)
    return (
        _target_display(chosen), str(chosen.get("novnc_url") or ""),
        str(chosen.get("cdp_url") or "").rstrip("/"),
    )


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
    resolved_display, resolved_novnc_url, target_cdp_url = display or "", "", ""
    if execute:
        resolved_display, resolved_novnc_url, target_cdp_url = _resolve_vm_target_meta(vm, display)
        if not resolved_display:
            raise ValueError("Twinerd browser requires a verified display")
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
    # A live Chrome on this profile is reused below through /json/new; only a free profile is launched.
    live_port = live_cdp_port(snap, preferred=int(cdp_port), require=True)
    if live_port is None:
        clear_stale_locks(snap)

    launched_via = "subprocess"
    if live_port is not None:
        launched_via = "existing_browser"
    elif find_twinerd_mcp_bin():
        with TwinerdMcpClient() as client:
            _confirmed_call(client, "app_launch", {"command": cmd_str, "target_id": vm})
            launched_via = "twinerd-mcp"
    else:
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
        if not requested_open and url:
            # Chrome already listening on cdp_url ignores --new-window subprocess launches;
            # open the requested URL directly over CDP (/json/new) and verify the tab list.
            cdp_base_open = cdp_url.rstrip("/")
            new_tab_url = f"{cdp_base_open}/json/new?{urllib.parse.quote(url, safe='')}"
            opened_via_cdp = False
            for req_method in ("PUT", "GET"):
                try:
                    req_obj = urllib.request.Request(new_tab_url, method=req_method)
                    with urllib.request.urlopen(req_obj, timeout=1.5) as resp:
                        if int(getattr(resp, "status", 200)) == 200:
                            opened_via_cdp = True
                            break
                except Exception:
                    continue
            if opened_via_cdp:
                open_targets, requested_open = _inspect_open_targets(cdp_url, requested_origin)
                if requested_open:
                    launched_via = "cdp_new_tab"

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
        "app_launch_error": None,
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

