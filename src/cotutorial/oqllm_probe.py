"""Sequential availability + latency probe for every model exposed by api.oqllm.com.

Each model is called one at a time (parallel calls make the relay fail with SQLite lock
errors). A model that cannot answer is classified with the exact human approval it needs,
together with a ready one-click TellMesh URL, so a multi-step approval tutorial can send
the owner to the right page. No secret is ever printed.

    python3 -m cotutorial.oqllm_probe [--model ID ...] [--device linux-711b] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cotutorial.oqllm_bridge import DEFAULT_OQLLM_API, resolve_oqllm_token

PROMPT = "Odpowiedz jednym slowem: OK"
PRIMARY_DEVICE = "linux-711b"
_OP_RE = re.compile(r"^proc://device/(?P<device>[A-Za-z0-9_-]{1,64})/(?P<group>[a-z0-9][a-z0-9._-]{0,39})/")

# Fetch signature: (method, url, headers, body_or_None, timeout) -> (status, text)
Fetch = Callable[[str, str, Dict[str, str], Optional[bytes], float], Tuple[int, str]]


def _default_fetch(method: str, url: str, headers: Dict[str, str], body: Optional[bytes], timeout: float) -> Tuple[int, str]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def _json(text: str) -> Dict[str, Any]:
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def classify(status: Optional[int], text: str, *, kind: str = "chat") -> Dict[str, Any]:
    """Map one OQLLM response to a state, a human reason and the approval it needs."""
    data = _json(text)
    err = str(data.get("error") or "")
    if status is None:
        return {"state": "error", "reason": text[:160] or "brak odpowiedzi"}
    if status == 200:
        if kind == "embed":
            vec = (data.get("data") or [{}])[0].get("embedding") or []
            return {"state": "available", "reason": f"embedding dim={len(vec)}" if vec else "ok"}
        msg = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return {"state": "available", "reason": str(msg).strip().replace("\n", " ")[:60] or "ok"}
    if status == 403 and err == "tellmesh_pregrant_required":
        return {
            "state": "needs_pregrant",
            "reason": "czeka na pre-grant TellMesh dla tej operacji",
            "operation_uri": data.get("operation_uri"),
            "device_id": data.get("device_id"),
            "request_id": data.get("request_id"),
            "permissions_url": data.get("permissions_url"),
            "standing_grant_url": data.get("standing_grant_url"),
        }
    if status == 403 and "not shared with your account" in str(data.get("message") or data.get("error") or ""):
        return {"state": "not_shared", "reason": "model nieudostepniony temu kontu (udostepnij go w user.oqllm.com)"}
    if status == 502 and err == "tellmesh_dispatch_failed":
        tm = data.get("tellmesh_status")
        return {
            "state": "dispatch_denied",
            "reason": f"TellMesh odrzucil proc_call (HTTP {tm}): token CLI wymaga scope=control i musi obejmowac to urzadzenie",
            "device_id": data.get("device_id"),
        }
    if status == 504 and err == "tellmesh_timeout":
        return {
            "state": "slow",
            "reason": "urzadzenie nie odpowiedzialo w limicie jednego zadania (polecenie moze sie jeszcze wykonywac)",
            "device_id": data.get("device_id"),
            "command_id": data.get("command_id"),
        }
    if status == 502 and err == "tellmesh_device_error":
        return {
            "state": "device_error",
            "reason": f"urzadzenie zglosilo blad: {str(data.get('detail') or '')[:140] or 'brak szczegolow'}",
            "device_id": data.get("device_id"),
            "command_id": data.get("command_id"),
        }
    if status == 404:
        return {"state": "endpoint_missing", "reason": "brak endpointu na api.oqllm.com (404)"}
    if status in (500, 503):
        return {"state": "server_error", "reason": f"blad serwera HTTP {status} (sprobuj ponownie; czesc bledow to blokada SQLite)"}
    return {"state": "error", "reason": f"HTTP {status}: {(data.get('message') or err or text)[:120]}"}


def approval_url(result: Dict[str, Any], *, model: str = "", primary_device: str = PRIMARY_DEVICE) -> str:
    """One-click TellMesh URL that resolves the blocking state, or an empty string.

    OQLLM keeps a single private `tellmesh_cli` token, so a control-scope link is only safe for
    the device that token is bound to (`primary_device`); a link for another device would
    overwrite the Lockerless entry and break the first one.
    """
    from cotutorial.secret_relay import build_tellmesh_zero_token_connect_plan

    state = result.get("state")
    device = str(result.get("device_id") or "")
    group = "twinerd" if model.startswith("twinerd/") else "llm"
    match = _OP_RE.match(str(result.get("operation_uri") or ""))
    if match:
        device, group = match.group("device"), match.group("group")
    if not device:
        return ""
    if state == "dispatch_denied" and device != primary_device:
        # Another device: its own token goes to Lockerless only; `oqllm_bind` then registers it per device.
        from cotutorial.oqllm_bind import DEVICE_RE, device_connect_url

        return device_connect_url(device, group=group) if DEVICE_RE.match(device) else ""
    if state == "needs_pregrant":
        # The relay knows the exact caller principal (cli:<token id>) and operation group; prefer its link.
        relay_url = str(result.get("standing_grant_url") or "")
        if relay_url.startswith("https://tellmesh.com/login/permissions.html?"):
            return relay_url
        plan = build_tellmesh_zero_token_connect_plan(device_id=device, group=group, check=False)
        return str(plan["pregrant_url"])
    if state == "dispatch_denied":
        plan = build_tellmesh_zero_token_connect_plan(device_id=device, group=group, scope="control", ttl="24h", check=False)
        return str(plan["connect_url"])
    return ""


def list_models(api_base: str, api_key: str, *, timeout: float = 30.0, fetch: Fetch = _default_fetch) -> List[Dict[str, Any]]:
    status, text = fetch("GET", f"{api_base}/v1/models", {"X-API-Key": api_key}, None, timeout)
    if status != 200:
        raise RuntimeError(f"GET /v1/models returned HTTP {status}")
    return [m for m in (_json(text).get("data") or []) if isinstance(m, dict) and m.get("id")]


def _call(api_base: str, api_key: str, model: str, kind: str, timeout: float, fetch: Fetch, resume_attempts: int = 0) -> Dict[str, Any]:
    if kind == "embed":
        url, body = f"{api_base}/v1/embeddings", {"model": model, "input": "test"}
    else:
        url = f"{api_base}/v1/chat/completions"
        body = {"model": model, "stream": False, "max_tokens": 16, "messages": [{"role": "user", "content": PROMPT}]}
    headers = {"X-API-Key": api_key, "Content-Type": "application/json"}
    started = time.monotonic()
    resumed = 0
    while True:
        try:
            status, text = fetch("POST", url, headers, json.dumps(body).encode(), timeout)
        except Exception as exc:  # network error or timeout
            return {"http": None, "sec": round(time.monotonic() - started, 2), "resumed": resumed, **classify(None, f"{type(exc).__name__}: {exc}", kind=kind)}
        result = classify(status, text, kind=kind)
        # A slow device command is resumed by id (the relay neither re-approves nor re-dispatches it).
        if result["state"] == "slow" and result.get("command_id") and resumed < resume_attempts and kind == "chat":
            body = {**body, "command_id": result["command_id"]}
            resumed += 1
            continue
        return {"http": status, "sec": round(time.monotonic() - started, 2), "resumed": resumed, **result}


def probe_models(
    models: Optional[Sequence[str]] = None,
    *,
    device: str = "",
    api_base: str = DEFAULT_OQLLM_API,
    api_key: Optional[str] = None,
    timeout: float = 150.0,
    primary_device: str = PRIMARY_DEVICE,
    resume_attempts: int = 3,
    fetch: Fetch = _default_fetch,
) -> List[Dict[str, Any]]:
    """Probe models sequentially; a model that answers is called a second time for its warm latency."""
    key = api_key or resolve_oqllm_token()
    if not key:
        raise RuntimeError("OQLLM API key not configured (OQLLM_API_KEY or ~/.config/oqllm/credentials.json).")
    catalog = list_models(api_base, key, fetch=fetch)
    owners = {str(m["id"]): str(m.get("owned_by") or "") for m in catalog}
    wanted = list(models) if models else list(owners)
    if device:
        wanted = [m for m in wanted if device in owners.get(m, "") or device in m]
    rows: List[Dict[str, Any]] = []
    for model in wanted:
        kind = "embed" if "embed" in model.lower() else "chat"
        first = _call(api_base, key, model, kind, timeout, fetch, resume_attempts)
        row: Dict[str, Any] = {"model": model, "owned_by": owners.get(model, ""), "kind": kind, **first, "cold_sec": first["sec"], "warm_sec": None}
        row.pop("sec", None)
        if first["state"] == "available":
            row["warm_sec"] = _call(api_base, key, model, kind, timeout, fetch, resume_attempts)["sec"]
        row["approve_url"] = approval_url(row, model=model, primary_device=primary_device)
        if row["state"] == "dispatch_denied" and row["approve_url"] and str(row.get("device_id") or "") != primary_device:
            row["reason"] += f"; inne urzadzenie niz {primary_device}: kliknij link, potem uruchom `python3 -m cotutorial.oqllm_bind --device {row['device_id']}`"
        rows.append(row)
    return rows


def format_table(rows: Sequence[Dict[str, Any]]) -> str:
    lines = [f"{'MODEL':42} {'DOSTEPNY':9} {'COLD':>7} {'WARM':>7}  STAN / CO ZROBIC"]
    for r in rows:
        ok = "tak" if r["state"] == "available" else "nie"
        cold = f"{r['cold_sec']}s" if r.get("cold_sec") is not None else "-"
        warm = f"{r['warm_sec']}s" if r.get("warm_sec") is not None else "-"
        resumed = f" (wznowiono {r['resumed']}x)" if r.get("resumed") else ""
        lines.append(f"{r['model']:42} {ok:9} {cold:>7} {warm:>7}  [{r['state']}] {r['reason']}{resumed}")
        if r.get("approve_url"):
            lines.append(f"!{r['approve_url']}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m cotutorial.oqllm_probe", description=__doc__.splitlines()[0])
    ap.add_argument("--gitev", action="store_true", help="Verify GitEv's assigned OQLLM route (JSON)")
    ap.add_argument("--model", action="append", default=[], help="Model id (repeatable); default = every id from /v1/models")
    ap.add_argument("--device", default="", help="Only models owned by / routed to this TellMesh device")
    ap.add_argument("--primary-device", default=PRIMARY_DEVICE, help="Device the OQLLM tellmesh_cli token is bound to")
    ap.add_argument("--resume-attempts", type=int, default=3, help="How many times to resume a command that timed out on the relay (each wait is up to 50 s)")
    ap.add_argument("--timeout", type=float, default=150.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--report-only", action="store_true", help="Always exit 0 (use as an informational tutorial step)")
    args = ap.parse_args(argv)
    if args.gitev:
        if args.model or args.device or args.report_only:
            ap.error("--gitev cannot be combined with --model, --device or --report-only")
        from .gitev_route import main as gitev_main
        return gitev_main(["check"])
    try:
        rows = probe_models(args.model or None, device=args.device, timeout=args.timeout, primary_device=args.primary_device, resume_attempts=max(0, args.resume_attempts))
    except Exception as exc:
        print(f"oqllm_probe: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(rows, indent=2, ensure_ascii=False) if args.json else format_table(rows))
    blocked = [r for r in rows if r["state"] != "available"]
    return 0 if (args.report_only or not blocked) else 2


if __name__ == "__main__":
    raise SystemExit(main())
