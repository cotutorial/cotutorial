"""Co-Tutorial multi-environment task & step router delegating to `twinerd_tui.task_router` when installed."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence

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
    payload = _step_to_payload(step)
    tr = _load_twinerd_router() if use_twinerd_tui else None
    if payload.get("actor") == "human":
        payload["intent"] = "human_gate"

    if tr is not None:
        resolved_env = env or tr.detect_environment_profile(probe_cdp=False)
        decision = tr.route_step(payload, env=resolved_env)
        out = decision.to_dict()
        out["executor"] = _ADAPTER_TO_EXECUTOR.get(decision.selected_adapter, "shell")
        out["router_backend"] = "twinerd-tui"
        return out

    return _fallback_route_step(payload, env)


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

    for step in tutorial.steps:
        dec = route_tutorial_step(step, env=env, use_twinerd_tui=use_twinerd_tui)
        backend = str(dec.get("router_backend") or backend)
        decisions.append(dec)
        ex = str(dec.get("executor") or "shell")
        executor_counts[ex] = executor_counts.get(ex, 0) + 1
        if dec.get("human_gate_required"):
            human_gates += 1

    return {
        "schema": "cotutorial.task-route/v1",
        "tutorial_id": tutorial.id,
        "router_backend": backend,
        "step_count": len(decisions),
        "human_gate_count": human_gates,
        "executor_counts": executor_counts,
        "decisions": decisions,
    }


__all__ = ["route_tutorial", "route_tutorial_step"]
