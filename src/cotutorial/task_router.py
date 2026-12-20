"""Co-Tutorial multi-environment task & step router delegating to `twinerd_tui.task_router` when installed."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence

from cotutorial.action_routing import bind_native_route, prepare_native_route
from cotutorial.execution_metrics import measured
from cotutorial.models import Tutorial, TutorialStep

_ADAPTER_TO_EXECUTOR: Dict[str, str] = {
    "human_gate": "human_gate",
    "cotutorial_scoped_tab": "twinerd",
    "twinerd_cdp_direct": "twinerd",
    "twinerd_mcp_novnc": "twinerd",
    "twinerd_tui_html_ascii": "surface",
    "img2nl_ocr_vision": "surface",
    "vdisplay_control": "surface",
    "vql_vector_scene": "surface",
    "nlp2cmd_forms": "nlp2cmd",
    "curllm_forms": "nlp2cmd",
    "formap_detector": "nlp2cmd",
    "nlp2cmd_desktop": "nlp2cmd",
    "gillm_gui": "surface",
    "shell_api_direct": "shell",
}

_GATE_MARKERS = (
    "captcha",
    "turnstile",
    "recaptcha",
    "hcaptcha",
    "verify you are human",
    "2fa",
    "totp",
    "otp",
    "one-time",
    "mfa",
)


_ROUTER_PRESETS = frozenset({
    "local-wayland-uinput",
    "local-x11-user",
    "headless-ci",
    "docker-novnc",
    "logged-in-cdp-tab",
    "remote-ssh-sudo",
})


def resolve_router_env(
    env: Optional[str] = None,
    *,
    tab_url: Optional[str] = None,
    novnc_url: Optional[str] = None,
) -> Optional[str]:
    """Map Cotutorial `--env` values and tab/noVNC URLs to router environment presets."""
    norm = str(env or "").strip().lower()
    if norm in _ROUTER_PRESETS:
        return norm
    if tab_url:
        return "logged-in-cdp-tab"
    if novnc_url or norm in {"twinerd", "kasm", "docker"}:
        return "docker-novnc"
    if norm == "ssh":
        return "remote-ssh-sudo"
    if norm in {"willmux", "headless"}:
        return "headless-ci"
    # "local", "auto", or empty -> let router auto-detect host display & privileges (or fallback headless)
    return None


def _step_to_payload(step: TutorialStep | Mapping[str, Any]) -> Dict[str, Any]:
    if isinstance(step, TutorialStep):
        cmds = " ".join(str(a.get("cmd") or "") for a in step.actions if isinstance(a, Mapping))
        url = ""
        for a in step.actions:
            if isinstance(a, Mapping) and isinstance(a.get("url"), str):
                url = a["url"]
                break
        if not url:
            m = re.search(r"https?://[^\s'\"<>]+", f"{step.description} {cmds}")
            if m:
                url = m.group(0)
        return {
            "step_id": step.id,
            "description": f"{step.title} {step.description} {cmds}".strip(),
            "url": url,
            "actor": step.actor,
            "kind": step.kind,
            "requires_root": "sudo " in cmds or "[root]" in step.title.lower(),
        }
    return dict(step)


def _load_twinerd_router() -> Optional[Any]:
    try:
        from twinerd_tui import task_router as _tr

        return _tr
    except ImportError:
        return None


def _fallback_route_step(payload: Mapping[str, Any], env: Optional[str]) -> Dict[str, Any]:
    desc = str(payload.get("description") or "").lower()
    url = str(payload.get("url") or "")
    actor = str(payload.get("actor") or "machine")
    env_name = str(env or ("logged-in-cdp-tab" if url else "headless-ci"))

    if actor == "human" or payload.get("has_captcha") or payload.get("requires_2fa") or any(k in desc for k in _GATE_MARKERS):
        return {
            "step_id": str(payload.get("step_id") or payload.get("id") or "step-1"),
            "selected_adapter": "human_gate",
            "executor": "human_gate",
            "environment": env_name,
            "privilege_used": "unprivileged",
            "human_gate_required": True,
            "reason": "human boundary enforced in stdlib fallback",
            "score": 100.0,
            "router_backend": "cotutorial-stdlib-fallback",
        }

    is_secret = bool(payload.get("takes_secret") or any(k in desc for k in ("password", "haslo", "secret", "lockerless")))
    is_login = bool(payload.get("requires_login") or any(k in desc for k in ("logged-in", "portal", "session")))
    is_root = bool(payload.get("requires_root") or "sudo " in desc or "/etc/" in desc)
    if is_root and "sudo" not in env_name and not (hasattr(os, "geteuid") and os.geteuid() == 0):
        return {
            "step_id": str(payload.get("step_id") or payload.get("id") or "step-1"),
            "selected_adapter": "human_gate",
            "executor": "human_gate",
            "environment": env_name,
            "privilege_used": "unprivileged",
            "human_gate_required": True,
            "reason": "sudo-root privilege not granted in fallback environment",
            "score": 100.0,
            "router_backend": "cotutorial-stdlib-fallback",
        }

    if (is_login or is_secret) and url:
        adapter = "cotutorial_scoped_tab"
        priv = "scoped-tab"
    elif "twinerd-action" in desc or "novnc" in desc or "desktop" in desc:
        adapter = "twinerd_mcp_novnc"
        priv = "unprivileged"
    elif any(k in desc for k in ("form", "formularz", "fill", "nip")) and url and shutil.which("nlp2cmd"):
        adapter = "nlp2cmd_forms"
        priv = "unprivileged"
    elif "ascii" in desc or "html" in desc:
        adapter = "twinerd_tui_html_ascii"
        priv = "unprivileged"
    else:
        adapter = "shell_api_direct"
        priv = "sudo-root" if is_root else "unprivileged"

    return {
        "step_id": str(payload.get("step_id") or payload.get("id") or "step-1"),
        "selected_adapter": adapter,
        "executor": _ADAPTER_TO_EXECUTOR.get(adapter, "shell"),
        "environment": env_name,
        "privilege_used": priv,
        "human_gate_required": False,
        "reason": "deterministic stdlib fallback routing",
        "score": 85.0,
        "router_backend": "cotutorial-stdlib-fallback",
    }


def route_tutorial_step(
    step: TutorialStep | Mapping[str, Any],
    *,
    env: Optional[str] = None,
    use_twinerd_tui: bool = True,
) -> Dict[str, Any]:
    """Route a single `TutorialStep` or step mapping to an adapter and `cotutorial` executor."""
    tr = _load_twinerd_router() if use_twinerd_tui else None
    resolved = resolve_router_env(env)
    if tr is not None and not resolved:
        resolved = tr.detect_environment_profile(probe_cdp=False)
    return _route_step(_routing_payload(step), tr, resolved or env)


def _routing_payload(step: TutorialStep | Mapping[str, Any]) -> Dict[str, Any]:
    payload = _step_to_payload(step)
    if payload.get("actor") == "human":
        payload["intent"] = "human_gate"
    prepare_native_route(step, payload)
    return payload


def _route_step(payload: Dict[str, Any], tr: Any, env: Any) -> Dict[str, Any]:
    if tr is not None:
        decision = tr.route_step(payload, env=env)
        out = decision.to_dict()
        out["executor"] = _ADAPTER_TO_EXECUTOR.get(decision.selected_adapter, "shell")
        out["router_backend"] = "twinerd-tui"
    else:
        out = _fallback_route_step(payload, env)
    return bind_native_route(payload, out)


def _routing_key(payloads: List[Dict[str, Any]], env: Optional[str]) -> str:
    data = json.dumps([env, payloads], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def matches_routing_plan(plan: Dict[str, Any], tutorial: Tutorial, env: Optional[str]) -> bool:
    """The same tutorial ID may be rendered with different actions or approval requirements."""
    decisions = plan.get("decisions")
    if plan.get("tutorial_id") != tutorial.id or not isinstance(decisions, list):
        return False
    if len(decisions) != len(tutorial.steps) or any(
        not isinstance(d, dict) or d.get("step_id") != step.id
        for d, step in zip(decisions, tutorial.steps)
    ):
        return False
    payloads = [_routing_payload(step) for step in tutorial.steps]
    return plan.get("routing_key") == _routing_key(payloads, env) and all(
        bind_native_route(payload, decision) == decision for payload, decision in zip(payloads, decisions)
    )


def route_tutorial(
    tutorial: Tutorial,
    *,
    env: Optional[str] = None,
    use_twinerd_tui: bool = True,
) -> Dict[str, Any]:
    """Route every step in a `Tutorial` DAG, summarizing executors and mandatory human gates."""
    decisions: List[Dict[str, Any]] = []
    executor_counts: Dict[str, int] = {}
    human_gates = 0
    backend = "cotutorial-stdlib-fallback"
    resolved_env = resolve_router_env(env)

    tr = _load_twinerd_router() if use_twinerd_tui and tutorial.steps else None
    profile = resolved_env
    if tr is not None and not profile:
        profile = tr.detect_environment_profile(probe_cdp=False)
    # Twinerd's workflow API probes installed adapters once for the full plan.
    # Older routers only expose route_step. Never cache probes across plans.
    route_workflow = getattr(tr, "route_workflow", None)
    payloads = [_routing_payload(step) for step in tutorial.steps]
    routing_key = _routing_key(payloads, resolved_env)
    if callable(route_workflow):
        routed = measured("routing", route_workflow, payloads, env=profile)["decisions"]
        if len(routed) != len(payloads):
            raise ValueError("Incomplete Twinerd routing decisions")
        for index, (step, dec) in enumerate(zip(tutorial.steps, routed)):
            if dec.get("step_id") != step.id:
                raise ValueError("Mismatched Twinerd routing decision")
            dec["executor"] = _ADAPTER_TO_EXECUTOR.get(dec["selected_adapter"], "shell")
            dec["router_backend"] = "twinerd-tui"
            routed[index] = bind_native_route(payloads[index], dec)
    else:
        routed = [_route_step(payload, tr, profile) for payload in payloads]
    for dec in routed:
        backend = str(dec.get("router_backend") or backend)
        decisions.append(dec)
        ex = str(dec.get("executor") or "shell")
        executor_counts[ex] = executor_counts.get(ex, 0) + 1
        if dec.get("human_gate_required"):
            human_gates += 1

    return {
        "schema": "cotutorial.task-route/v1",
        "tutorial_id": tutorial.id,
        "routing_key": routing_key,
        "router_backend": backend,
        "resolved_env": resolved_env or str(env or "auto"),
        "step_count": len(decisions),
        "human_gate_count": human_gates,
        "executor_counts": executor_counts,
        "decisions": decisions,
    }


def select_tutorial_executor(
    tutorial: Tutorial,
    *,
    env: Optional[str] = None,
    tab_url: Optional[str] = None,
    novnc_url: Optional[str] = None,
    use_twinerd_tui: bool = True,
) -> Dict[str, Any]:
    """Select an effective Cotutorial CLI executor (`twinerd`/`surface`/`shell`/`standard`) for `--executor auto`."""
    resolved_env = resolve_router_env(env, tab_url=tab_url, novnc_url=novnc_url)
    routed = route_tutorial(tutorial, env=resolved_env, use_twinerd_tui=use_twinerd_tui)
    non_human = [str(d.get("executor") or "") for d in routed["decisions"] if not d.get("human_gate_required")]
    human_gate_steps = [str(d.get("step_id") or "") for d in routed["decisions"] if d.get("human_gate_required")]

    if tab_url or novnc_url or "twinerd" in non_human:
        recommended = "twinerd"
    elif "surface" in non_human:
        recommended = "surface"
    elif "shell" in non_human or "nlp2cmd" in non_human:
        recommended = "shell"
    else:
        recommended = "standard"

    routed["recommended_executor"] = recommended
    routed["human_gate_steps"] = human_gate_steps
    routed["resolved_env"] = resolved_env or str(env or "auto")
    return routed


__all__ = ["resolve_router_env", "route_tutorial", "route_tutorial_step", "select_tutorial_executor"]
