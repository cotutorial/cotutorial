"""OQLLM integration bridge (api.oqllm.com + local 127.0.0.1:11437 + Vision + KVM planning)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from cotutorial import match_intent, redact_secrets
from cotutorial._compiled import normalize_transcript
from cotutorial.models import KvmDemoAction, Tutorial, TutorialStep

DEFAULT_OQLLM_API = "https://api.oqllm.com"
DEFAULT_LOCAL_OQLLM = "http://127.0.0.1:11437"
TEMPLATE_MATCH_THRESHOLD = 0.5
# The default chat model is an operation router: it answers with a route, never
# with prose. An analysis needs a text model and a bounded answer.
DEFAULT_ANALYSIS_MODEL = "subllm/auto"
ANALYSIS_MAX_TOKENS = 1500
ANALYSIS_TIMEOUT_S = 90.0


def _json_from_text(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", text)
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


class OqllmGenerationError(RuntimeError):
    """Structured OQLLM/TellMesh generation failure; no secret content is stored."""

    def __init__(self, message: str, *, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.details = dict(details or {})


def resolve_oqllm_token() -> Optional[str]:
    env_key = os.environ.get("OQLLM_API_KEY", "").strip()
    if env_key:
        return env_key
    cfg_dir = Path(os.environ.get("OQLLM_CONFIG_DIR") or (Path.home() / ".config" / "oqllm"))
    creds_file = cfg_dir / "credentials.json"
    if creds_file.is_file() and not creds_file.is_symlink():
        try:
            data = json.loads(creds_file.read_text(encoding="utf-8"))
            tok = str(data.get("api_key") or data.get("token") or "").strip()
            if tok:
                return tok
        except Exception:
            pass
    return None


def resolve_oqllm_base() -> str:
    return (os.environ.get("OQLLM_API") or DEFAULT_OQLLM_API).rstrip("/")


def load_builtin_templates() -> list[Dict[str, Any]]:
    data_dir = Path(__file__).resolve().parent / "data"
    doc = json.loads((data_dir / "builtin-templates.json").read_text(encoding="utf-8"))
    templates = list(doc.get("templates") or [])
    seen = {t.get("id") for t in templates}
    extra_path = data_dir / "uribus-scenarios.json"
    if extra_path.is_file():
        extra_doc = json.loads(extra_path.read_text(encoding="utf-8"))
        for item in extra_doc.get("templates") or []:
            tid = item.get("id")
            if tid and tid not in seen:
                seen.add(tid)
                templates.append(item)
    return templates


def get_template(template_id: str) -> Optional[Dict[str, Any]]:
    for item in load_builtin_templates():
        if item.get("id") == template_id:
            return item
    return None


def select_best_template(query: str) -> tuple[Dict[str, Any], float]:
    from cotutorial.heyasa_publish import LOCAL_TEMPLATE, TEMPLATE, release_plan

    templates = load_builtin_templates()
    release = release_plan(query)
    if release is not None:
        return next(t for t in templates if t["id"] == release["template_id"]), 1.0
    templates = [t for t in templates if t["id"] not in (TEMPLATE, LOCAL_TEMPLATE)]
    entries = [f"{t['id']} {t['title']} {' '.join(t.get('tags') or [])} {t.get('summary', '')}" for t in templates]
    idx, score = match_intent(query, entries)
    if idx < 0 or idx >= len(templates):
        return templates[0], 0.0
    return templates[idx], score


def _oqllm_headers(auth_key: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "HTTP-Referer": os.environ.get("OPENROUTER_APP_URL", "https://cotutorial.com"),
        "X-OpenRouter-Title": os.environ.get("OPENROUTER_APP_NAME", "cotutorial"),
    }
    if auth_key:
        headers["Authorization"] = f"Bearer {auth_key}"
    return headers


def _chat_completion_json(
    system_prompt: str,
    user_prompt: str,
    *,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    auth_key: Optional[str] = None,
    model: Optional[str] = None,
    json_schema: Optional[Dict[str, Any]] = None,
    gbnf_grammar: Optional[str] = None,
    timeout: float = 300.0,
    receipt_sink: Optional[List[str]] = None,
    max_resumes: int = 6,
    token_limit: Optional[int] = None,
) -> Dict[str, Any]:
    url = f"{(base_url or resolve_oqllm_base()).rstrip('/')}/v1/chat/completions"
    credential = auth_key if auth_key is not None else (api_key if api_key is not None else resolve_oqllm_token())
    headers = _oqllm_headers(credential)
    use_schema = json_schema is not None and os.environ.get("OQLLM_JSON_SCHEMA", "1") != "0"
    resp_fmt: Dict[str, Any] = (
        {"type": "json_schema", "json_schema": {"name": "cotutorial_tutorial_v1", "strict": True, "schema": json_schema}}
        if use_schema
        else {"type": "json_object"}
    )
    try:
        max_tokens = max(1, min(262144, int(os.environ.get("OQLLM_MAX_TOKENS", "262144"))))
    except ValueError:
        max_tokens = 2048
    if token_limit is not None:
        max_tokens = min(max_tokens, max(1, token_limit))
    payload: Dict[str, Any] = {
        "model": model or os.environ.get("OQLLM_MODEL") or "oqlos/system-one-router",
        "response_format": resp_fmt,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": redact_secrets(normalize_transcript(user_prompt))},
        ],
        "max_tokens": max_tokens,
        "forward_messages": True,
    }
    if gbnf_grammar:
        payload["grammar"] = gbnf_grammar

    def _send(body: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _error_payload(raw: str) -> Dict[str, Any]:
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except (TypeError, ValueError):
            return {}

    body = dict(payload)
    data: Optional[Dict[str, Any]] = None
    for attempt in range(max_resumes + 1):
        try:
            data = _send(body)
            break
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            error = _error_payload(raw)
            if (json_schema and exc.code in (400, 422)
                    and body.get("response_format", {}).get("type") == "json_schema"):
                body["response_format"] = {"type": "json_object"}
                continue
            command_id = error.get("command_id")
            if (exc.code == 504 or (exc.code == 502 and error.get("error") == "tellmesh_timeout")) and command_id and attempt < max_resumes:
                body["command_id"] = command_id
                try:
                    wait = float(error.get("retry_after_s", 5))
                except (TypeError, ValueError):
                    wait = 5.0
                time.sleep(min(30.0, max(0.0, wait)))
                continue
            details = {
                "http": exc.code,
                **{key: error[key] for key in ("error", "message", "device_id", "command_id", "retry_after_s", "detail")
                   if error.get(key) is not None},
            }
            raise OqllmGenerationError(
                str(error.get("message") or f"OQLLM HTTP {exc.code}"), details=details) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise OqllmGenerationError(
                "OQLLM request failed: " + type(exc).__name__, details={}) from exc
    if data is None:
        raise OqllmGenerationError("OQLLM generation did not finish", details={})
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise OqllmGenerationError("OQLLM response shape invalid", details={}) from exc
    if not isinstance(content, str):
        raise OqllmGenerationError("OQLLM response content is not text", details={})
    content = content.strip()
    receipt = None
    envelope = re.match(r"^proc_call\s+\S+\s+(?:ok\s+)?rc=(\d+)\s+receipt=(\S+)\s*\|\s*(.*)$", content, re.S)
    if envelope:
        receipt, content = envelope.group(2), envelope.group(3).strip()
    if receipt_sink is not None and receipt:
        receipt_sink.append(receipt)
    try:
        value = _json_from_text(content)
    except json.JSONDecodeError as exc:
        raise OqllmGenerationError(
            "OQLLM returned non-JSON content",
            details={"content_sha256": hashlib.sha256(content.encode()).hexdigest()}) from exc
    for _ in range(2):
        if not (isinstance(value, dict) and value.get("ok") is True
                and "device_id" in value and isinstance(value.get("content"), str)):
            break
        inner = value["content"].strip()
        inner_envelope = re.match(r"^proc_call\s+\S+\s+(?:ok\s+)?rc=(\d+)\s+receipt=(\S+)\s*\|\s*(.*)$", inner, re.S)
        if inner_envelope:
            receipt = inner_envelope.group(2)
            inner = inner_envelope.group(3).strip()
            if receipt_sink is not None:
                receipt_sink.append(receipt)
        try:
            value = _json_from_text(inner)
        except json.JSONDecodeError:
            break
    return value


def analyze_screen_vision(
    image_b64: str,
    prompt: str,
    *,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    media_type: str = "image/png",
    timeout: float = 25.0,
) -> Dict[str, Any]:
    """Send a captured Twinerd/noVNC desktop frame + redacted prompt to OQLLM /v1/vision/analyze."""
    url = f"{(base_url or resolve_oqllm_base()).rstrip('/')}/v1/vision/analyze"
    credential = api_key if api_key is not None else resolve_oqllm_token()
    headers = _oqllm_headers(credential)
    payload = {
        "image_base64": f"data:{media_type};base64,{image_b64}" if not image_b64.startswith("data:") else image_b64,
        "prompt": redact_secrets(normalize_transcript(prompt, max_chars=2000)),
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _is_human_sensitive_step(step: TutorialStep) -> bool:
    hay = f"{step.id} {step.boundary_code or ''} {step.title} {step.description}".lower()
    if step.actor == "human":
        return True
    return any(tok in hay for tok in ("password", "haslo", "2fa", "totp", "captcha", "turnstile", "lockerless put", "pem", "oauth"))


def plan_kvm_demo_actions(
    step: TutorialStep,
    *,
    screenshot_b64: Optional[str] = None,
    novnc_url: str = "",
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    use_llm: bool = True,
) -> List[KvmDemoAction]:
    """Plan bounded KVM connector actions (`kvm://` + `twinerd-mcp`) via OQLLM Vision/POA or deterministic fallback."""
    if _is_human_sensitive_step(step):
        links = ", ".join(step.bang_links[:2])
        msg = f"Human boundary: {step.title}" + (f" ({links})" if links else "")
        return [
            KvmDemoAction(
                step_id=step.id,
                description=f"Notify human inside noVNC and yield control: {msg}",
                kvm_uri="kvm://host/screen/query/capture",
                mcp_tool="desktop_notify",
                parameters={"title": "cotutorial: Twoja kolej", "message": redact_secrets(msg[:180]), "urgency": "normal"},
                human_only=True,
                rationale="Human-only / credential / 2FA / owner approval boundary — AI pauses and releases control.",
            )
        ]

    if use_llm and (api_key or resolve_oqllm_token() or base_url):
        prompt = (
            f"Given cotutorial step '{step.id}' ({step.title}): {redact_secrets(step.description)}. "
            "Return JSON {actions:[{description,kvm_uri,mcp_tool,parameters,human_only,rationale}]}. "
            "Allowed mcp_tool: app_launch,desktop_notify,desktop_observe,desktop_guarded_action,desktop_click,text_insert,keyboard_press. "
            "Allowed kvm_uri: app://host/desktop/command/launch, kvm://host/cdp/page/command/navigate, "
            "kvm://host/input/command/click, kvm://host/input/command/type, kvm://host/input/command/key, kvm://host/screen/query/capture. "
            "Never automate passwords/2FA/CAPTCHA."
        )
        try:
            raw: Dict[str, Any]
            if screenshot_b64:
                vis = analyze_screen_vision(screenshot_b64, prompt, base_url=base_url, api_key=api_key)
                txt = vis.get("analysis") or vis.get("text") or ""
                raw = vis if isinstance(vis.get("actions"), list) else (json.loads(txt) if isinstance(txt, str) and txt.strip().startswith("{") else {})
            else:
                raw = _chat_completion_json("Plan bounded VM KVM demonstration actions as strict JSON.", prompt, base_url=base_url, api_key=api_key)
            if isinstance(raw.get("actions"), list) and raw["actions"]:
                return [
                    KvmDemoAction(
                        step_id=step.id,
                        description=str(a.get("description") or step.title),
                        kvm_uri=str(a.get("kvm_uri") or "kvm://host/screen/query/capture"),
                        mcp_tool=str(a.get("mcp_tool") or "desktop_observe"),
                        parameters=dict(a.get("parameters") or {}),
                        human_only=bool(a.get("human_only", False)),
                        rationale=str(a.get("rationale") or "oqllm-vision-poa"),
                    )
                    for a in raw["actions"][:5]
                ]
        except Exception:
            pass

    actions: List[KvmDemoAction] = [
        KvmDemoAction(
            step_id=step.id,
            description=f"Announce step in noVNC OSD: {step.title}",
            kvm_uri="kvm://host/screen/query/capture",
            mcp_tool="desktop_notify",
            parameters={"title": f"cotutorial: {step.id}", "message": redact_secrets(step.title[:160]), "urgency": "normal"},
            human_only=False,
            rationale="OSD guidance in Twinerd VM before KVM action",
        )
    ]
    url = next((u for u in step.bang_links if u.startswith(("https://", "http://", "file://"))), "")
    if url:
        actions.append(
            KvmDemoAction(
                step_id=step.id,
                description=f"Open {url} in Twinerd VM embedded browser",
                kvm_uri="kvm://host/cdp/page/command/navigate",
                mcp_tool="app_launch",
                parameters={"command": f"xdg-open {url}"},
                human_only=False,
                rationale="Show exact target page inside VM embedded browser",
            )
        )
    else:
        actions.append(
            KvmDemoAction(
                step_id=step.id,
                description=f"Capture Twinerd VM desktop frame after {step.title}",
                kvm_uri="kvm://host/screen/query/capture",
                mcp_tool="desktop_observe",
                parameters={},
                human_only=False,
                rationale="Verify visual VM state via desktop_observe",
            )
        )
    return actions


def generate_tutorial(
    problem: str,
    *,
    template_id: Optional[str] = None,
    source_ticket_id: Optional[str] = None,
    transcript: str = "",
    lang: str = "pl",
    use_llm: bool = True,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    require_llm: bool = False,
) -> Tutorial:
    """Generate a validated cotutorial.tutorial/v1 DAG from template or OQLLM."""
    if template_id:
        tpl = get_template(template_id)
        if tpl is None:
            raise ValueError(f"Unknown tutorial template: {template_id}")
        return Tutorial.from_dict({**tpl, "generator": "builtin-template"})

    safe_problem = redact_secrets(normalize_transcript(problem, max_chars=4000))
    safe_transcript = redact_secrets(normalize_transcript(transcript, max_chars=8000)) if transcript else ""

    if require_llm and not use_llm:
        raise OqllmGenerationError("OQLLM generation is required but LLM use is disabled", details={})
    if require_llm and not (api_key or resolve_oqllm_token() or base_url):
        raise OqllmGenerationError("OQLLM API key not configured", details={})

    from cotutorial.contracts import build_tutorial_json_schema
    from cotutorial.decision import decide_action_uri, enforce_secret_boundaries
    from cotutorial.subactor_tutorial import subactor_tutorial

    pre_decision = decide_action_uri(safe_problem, use_remote=False)
    review = subactor_tutorial(
        safe_problem, pre_decision, source_ticket_id=source_ticket_id, transcript=safe_transcript,
    )
    if review is not None:
        if require_llm:
            raise OqllmGenerationError("A local Subactor review cannot satisfy mandatory model generation", details={})
        return review
    slots = pre_decision.get("slots") or {}

    if use_llm and (api_key or resolve_oqllm_token() or base_url):
        urn_hint = (
            f"urn:lockerless:secret:{slots['entry']}:{slots.get('field', 'api_key')}"
            if slots.get("entry")
            else "urn:lockerless:secret:<entry>:<field>"
        )
        sys_prompt = (
            "Generate a JSON object matching schema cotutorial.tutorial/v1 with keys: "
            "id, title, summary, tags, steps (each step: id, title, actor ('machine'|'human'), "
            "kind ('read'|'write'|'manual'), description, depends_on, bang_links, bang_commands, boundary_code, "
            "actions ([{uri, payload, fallback_uri?}]), sensors ([{uri, description}]), triggers ([{uri, on_uri_pattern, on_statuses}])). "
            "Allowed URI schemes: vm://twinerd/*, browser://cdp/* (with fallback_uri: browser://kvm/page/command/navigate), "
            "kvm://, shell://local/exec, proc://, subactor://, org://, secret://lockerless/*, human://handoff/*. "
            f"Refer to secrets ONLY via Resource URN ({urn_hint}), NEVER raw passwords/OTP/keys in payloads or chat. "
            f"Selected primary action URI hint: {pre_decision['selected_uri']}. "
            f"Separate machine probes from human-only permission boundaries. Language: {lang}."
        )
        user_prompt = f"Slots: {json.dumps(slots, ensure_ascii=False)}\nProblem:\n{safe_problem}\n\nTranscript:\n{safe_transcript}".strip()
        receipts: List[str] = []
        try:
            raw = _chat_completion_json(
                sys_prompt,
                user_prompt,
                base_url=base_url,
                auth_key=api_key,
                json_schema=build_tutorial_json_schema(),
                receipt_sink=receipts,
            )
            if not (isinstance(raw, dict) and isinstance(raw.get("steps"), list) and raw["steps"]):
                raise OqllmGenerationError("OQLLM returned no tutorial steps", details={"keys": sorted(raw) if isinstance(raw, dict) else type(raw).__name__, "content_preview": (str(raw.get("content"))[:600] if isinstance(raw, dict) else "")})
            raw.setdefault("generator", "oqllm")
            cand = Tutorial.from_dict(raw)
            cand, _adjustments = enforce_secret_boundaries(cand)
            from cotutorial.urirun_gate import evaluate_urirun_acceptance
            if not evaluate_urirun_acceptance(cand)["accepted"]:
                raise OqllmGenerationError("OQLLM tutorial rejected by validation", details={})
            if receipts:
                print(f"cotutorial: OQLLM TellMesh receipt {receipts[0]}", file=sys.stderr)
            return cand
        except Exception as exc:
            error = exc if isinstance(exc, OqllmGenerationError) else OqllmGenerationError(type(exc).__name__, details={})
            if require_llm:
                raise error
            print(f"cotutorial: OQLLM generation unavailable; deterministic fallback used: {error}", file=sys.stderr)

    best, score = select_best_template(safe_problem + "\n" + safe_transcript)
    data = dict(best)
    if score < TEMPLATE_MATCH_THRESHOLD:
        data = {
            "id": "custom-operational-triage",
            "title": f"Operational Runbook: {safe_problem[:72]}",
            "summary": (
                "No built-in template matched the request (deterministic fallback). "
                "Pass --template <id> or a scenario file for the requested operation; "
                "this generic triage plan is not a matched template."
            ),
            "tags": ["operational", "triage"],
            "generator": "deterministic-fallback",
            "steps": [
                {"id": "step-1-machine-context", "title": "Collect environment & auth readiness", "actor": "machine", "kind": "read",
                 "description": f"Verify local CLI, PersonAuth, OQLLM and Lockerless status for: {safe_problem}", "probe": {"type": "oqllm_ready"}},
                {"id": "step-2-human-action", "title": "Perform owner-only permission or configuration action", "actor": "human", "kind": "manual",
                 "depends_on": ["step-1-machine-context"], "boundary_code": "owner_action_required", "description": safe_problem, "bang_commands": ["cotutorial doctor"]},
                {"id": "step-3-verify-outcome", "title": "Confirm the action took effect", "actor": "human", "kind": "manual",
                 "depends_on": ["step-2-human-action"], "boundary_code": "owner_effect_confirmed",
                 "description": "Only the owner can confirm the effect of the action: state what changed and how it was observed. A machine re-read of the readiness probe cannot verify an effect it never measured."},
            ],
        }
    else:
        data["generator"] = f"template-matched(score={score:.2f})"
    return Tutorial.from_dict(data)


def analyze_blocker(
    tutorial: Tutorial,
    step_id: str,
    probe_output: Dict[str, Any],
    *,
    lang: str = "pl",
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Analyze a failed probe or human boundary via OQLLM with deterministic fallback.

    The model explains; it never adds an effect. Only links and commands that the
    step itself declares are returned, and a human boundary stays with the human.
    A fallback names its reason, so a broken model route is visible.
    """
    safe_obs = redact_secrets(json.dumps(probe_output, ensure_ascii=False))
    step = next((s for s in tutorial.steps if s.id == step_id), None)
    needs_human = bool((step and step.actor == "human") or probe_output.get("needs_human"))
    fallback_reason = "no_model_credential"
    if api_key or resolve_oqllm_token() or base_url:
        try:
            sys_prompt = (
                "Analyze an operational blocker. Return JSON with keys: "
                "root_cause, next_actor ('human'|'machine'), action_summary. "
                "Use only the observation and the step purpose. Do not propose commands, "
                f"approvals or a manual merge. Language: {lang}."
            )
            user_prompt = (
                f"Tutorial: {tutorial.id}\nStep: {step_id}\n"
                f"Purpose: {redact_secrets(step.description) if step else ''}\nObservation: {safe_obs}"
            )
            request: Dict[str, Any] = {
                "base_url": base_url,
                "api_key": api_key,
                "model": (os.environ.get("OQLLM_ANALYSIS_MODEL") or os.environ.get("OQLLM_MODEL")
                          or DEFAULT_ANALYSIS_MODEL),
                "timeout": ANALYSIS_TIMEOUT_S,
                "max_resumes": 1,
                "token_limit": ANALYSIS_MAX_TOKENS,
            }
            res = _chat_completion_json(sys_prompt, user_prompt, **request)
            if isinstance(res, dict) and str(res.get("root_cause") or "").strip():
                actor = res.get("next_actor")
                return {
                    "source": "oqllm",
                    "step_id": step_id,
                    "next_actor": "human" if needs_human or actor not in ("human", "machine") else actor,
                    "root_cause": str(res["root_cause"]).strip(),
                    "action_summary": str(res.get("action_summary") or "").strip(),
                    "bang_links": step.bang_links if step else [],
                    "bang_commands": step.bang_commands if step else [],
                }
            fallback_reason = "model_returned_no_root_cause"
        except OqllmGenerationError as exc:
            code = exc.details.get("error") or exc.details.get("http")
            fallback_reason = f"model_request_failed:{code}" if code else "model_request_failed"
        except Exception as exc:
            fallback_reason = f"model_request_failed:{type(exc).__name__}"

    return {
        "source": "deterministic-fallback",
        "fallback_reason": fallback_reason,
        "step_id": step_id,
        "next_actor": "human" if needs_human else "machine",
        "root_cause": probe_output.get("message") or "Step requires prerequisite state or owner authorization.",
        "action_summary": step.description if step else "Review observation and execute ! commands.",
        "bang_links": step.bang_links if step else [],
        "bang_commands": step.bang_commands if step else ["cotutorial doctor"],
    }


def poa_route(query: str, *, base_url: Optional[str] = None, api_key: Optional[str] = None, timeout: float = 10.0) -> Dict[str, Any]:
    url = f"{(base_url or resolve_oqllm_base()).rstrip('/')}/v1/poa/route"
    credential = api_key if api_key is not None else resolve_oqllm_token()
    headers = _oqllm_headers(credential)
    req = urllib.request.Request(url, data=json.dumps({"query": redact_secrets(query)}).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def delegated_chat_completion(
    prompt: str,
    *,
    permit: str,
    base_url: Optional[str] = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Invoke OQLLM `POST /v1/delegated/chat` using a single-use TellMesh/Lockerless permit."""
    url = f"{(base_url or resolve_oqllm_base()).rstrip('/')}/v1/delegated/chat"
    headers = _oqllm_headers(permit)
    payload = {"prompt": redact_secrets(normalize_transcript(prompt))}
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))
