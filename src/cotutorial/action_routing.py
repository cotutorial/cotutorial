"""Match a step's declared action format before selecting a text-based adapter."""
from __future__ import annotations

import json
from typing import Any, Mapping

from cotutorial.models import TutorialStep

_COMMANDS = {f"{family}-action{suffix}" for family in ("twinerd", "gui", "tui", "vui")
             for suffix in ("", "-b64")}
_GATE = ("captcha", "turnstile", "verify you are human", "2fa", "otp", "one-time",
         "mfa", "kod sms", "approve", "zatwierdz", "zatwierdź", "human gate")
_SECRET = ("password", "haslo", "hasło", "secret", "lockerless", "vault", "api key", "token", "pesel")
_ROOT = ("sudo", "/etc/", "systemctl", "[root]", "root ")


def display_commands(step: TutorialStep) -> list[str]:
    """Keep arguments out of paused step results, including undecodable commands."""
    from cotutorial.surface_executor import redact_surface_action

    displayed = []
    for command in step.bang_commands:
        prefix = str(command).strip().split(maxsplit=1)
        if prefix and prefix[0] in _COMMANDS:
            displayed.append(f"{prefix[0]} [redacted]")
        else:
            displayed.append(redact_surface_action(command))
    return displayed


def _entry(entry: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Use the executor's own decoders, including its registry and URI forms."""
    from cotutorial.surface_executor import decode_surface_action
    from cotutorial.twinerd_executor import CDP_ACTION_NAMES, KVM_ACTION_NAMES, _coerce_action_from_dict

    nested = entry.get("payload")
    nested_cmd = nested.get("command") if isinstance(nested, Mapping) else None
    cmd = str(entry.get("cmd") or nested_cmd or "").strip()
    if cmd and (entry.get("action") or _coerce_action_from_dict({"uri": entry.get("uri")})):
        raise ValueError("Both command and action supplied")
    if nested_cmd and entry.get("cmd") and str(nested_cmd).strip() != cmd:
        raise ValueError("Conflicting command slots")
    action = _coerce_action_from_dict(dict(entry))
    if action is not None:
        if str(action.get("action") or "").lower().strip() not in CDP_ACTION_NAMES | KVM_ACTION_NAMES:
            raise ValueError("Unknown Twinerd action")
        return "twinerd", action
    surface = decode_surface_action(cmd)
    if surface:
        return "surface", surface[1]
    if cmd and cmd.split(maxsplit=1)[0] in _COMMANDS:
        raise ValueError("Missing or malformed action payload")
    return "other", {}


def _declared_actions(step: TutorialStep | Mapping[str, Any]) -> tuple[str, str]:
    if isinstance(step, TutorialStep):
        actions, commands = step.actions, step.bang_commands
    else:
        actions, commands = step.get("actions") or [], step.get("bang_commands") or []
        if not actions and (step.get("cmd") or step.get("uri") or step.get("action")):
            actions = [step]

    families: set[str] = set()
    values = []
    try:
        for entry in [*actions, *({"cmd": cmd} for cmd in commands if cmd)]:
            if not isinstance(entry, Mapping):
                families.add("other")
                continue
            family, data = _entry(entry)
            families.add(family)
            if data:
                values.append(data)
    except (ValueError, TypeError):
        return "human_gate", ""
    if families <= {"other"}:
        return "", ""
    if len(families) > 1:
        return "human_gate", ""
    return families.pop(), json.dumps(values, ensure_ascii=False, default=str).casefold()


def prepare_native_route(step: TutorialStep | Mapping[str, Any], payload: dict[str, Any]) -> None:
    """Pass the router a command family and safety flags, never the typed arguments."""
    payload.pop("_native_executor", None)
    family, content = _declared_actions(step)
    if not family:
        return
    if isinstance(step, TutorialStep):
        payload["description"] = f"{step.title} {step.description}".strip()
    else:
        payload["description"] = f"{step.get('title', '')} {step.get('description', '')}".strip()
    text = f"{payload['description']} {payload.get('url', '')} {content}".casefold()
    # A URL can be an argument of a fill action. Do not copy it, form fields
    # or unrecognised metadata into router diagnostics or command hints.
    for key in tuple(payload):
        if key not in {"id", "step_id", "description", "actor", "kind", "intent", "requires_root",
                       "has_captcha", "requires_2fa", "takes_secret", "requires_login"}:
            payload.pop(key)
    secret = payload.get("takes_secret") or any(marker in text for marker in _SECRET)
    requires_human = (
        family == "human_gate" or payload.get("intent") in ("human_gate", "root_ops")
        or payload.get("actor") == "human" or payload.get("kind") == "manual"
        or payload.get("requires_root") or payload.get("has_captcha") or payload.get("requires_2fa")
        or any(marker in text for marker in (*_GATE, *_ROOT))
        or (secret and family != "twinerd")
    )
    if requires_human:
        payload["intent"] = "human_gate"
        family = "human_gate"
    elif family == "twinerd":
        payload["intent"] = "web_form"
        payload["takes_secret"] = bool(secret)
    payload["_native_executor"] = family


def bind_native_route(payload: Mapping[str, Any], decision: dict[str, Any]) -> dict[str, Any]:
    """The backend may veto an explicit adapter, but cannot reinterpret its commands."""
    family = payload.get("_native_executor")
    if not family:
        return decision
    if decision.get("human_gate_required") or decision.get("selected_adapter") == "human_gate":
        family = "human_gate"
    gate = family == "human_gate"
    adapter = {"twinerd": "cotutorial_scoped_tab", "surface": "cotutorial_surface",
               "human_gate": "human_gate"}[family]
    # Do not publish a shell command hint or fallback chain for a typed action.
    return {
        "step_id": decision["step_id"],
        "environment": decision.get("environment"),
        "router_backend": decision.get("router_backend"),
        "selected_adapter": adapter,
        "executor": family,
        "privilege_used": "scoped-tab" if family == "twinerd" else "unprivileged",
        "human_gate_required": gate,
        "human_gate_reasons": decision.get("human_gate_reasons") or (["native_action_requires_review"] if gate else []),
        "reason": "Human review required for this step" if gate else "Explicit action format",
        "score": decision.get("score", 0.0),
    }
