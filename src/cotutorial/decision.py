"""System One single-pass typed URI decision (`NUL-019`..`NUL-022`), Policy-DSL gates, and static secret-boundary enforcement."""

from __future__ import annotations

import json
import os
import socket
import urllib.request
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from cotutorial import detect_negation, extract_slots, match_intent, redact_secrets
from cotutorial.contracts import COTUTORIAL_OPERATIONS, load_lockerless_contract
from cotutorial.models import Tutorial

SYSTEM_ONE_DECISION_SCHEMA = "wellmanifest.system-one-decision/v1"

_HUMAN_BOUNDARY_KEYWORDS = (
    "2fa",
    "totp",
    "otp",
    "captcha",
    "turnstile",
    "owner approval",
    "lockerless put",
    "pem",
    "password",
    "haslo",
)


def _cost_attribution_headers(auth_key: Optional[str]) -> Dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "HTTP-Referer": os.environ.get("OPENROUTER_APP_URL", "https://cotutorial.com"),
        "X-OpenRouter-Title": os.environ.get("OPENROUTER_APP_NAME", "cotutorial"),
        "X-Subactor-Application": "cotutorial",
        "X-Subactor-Function": "decide",
    }
    if auth_key:
        headers["Authorization"] = f"Bearer {auth_key}"
    return headers


def _normalize_decide_url(base: str) -> str:
    cleaned = base.strip().rstrip("/")
    return cleaned if cleaned.endswith("/v1/decide") else f"{cleaned}/v1/decide"


def _is_loopback_port_open(base_url: str, timeout: float = 0.25) -> bool:
    try:
        parsed = urlsplit(base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _resolve_decide_targets(
    base_url: Optional[str],
    decide_env_base: str,
    effective_key: Optional[str],
    local_base: str,
    remote_base: str,
) -> List[Tuple[str, Optional[str]]]:
    explicit = (base_url or decide_env_base or "").strip()
    if explicit:
        return [(_normalize_decide_url(explicit), effective_key)]
    targets: List[Tuple[str, Optional[str]]] = []
    disable_local = os.environ.get("COTUTORIAL_DISABLE_LOCAL_OQLLM", "").strip().lower() in ("1", "true", "yes")
    if not disable_local and _is_loopback_port_open(local_base):
        targets.append((_normalize_decide_url(local_base), effective_key))
    if effective_key:
        remote_url = _normalize_decide_url(remote_base)
        if all(u != remote_url for u, _ in targets):
            targets.append((remote_url, effective_key))
    return targets


def _candidate_index() -> Tuple[List[str], Dict[str, Dict[str, Any]], List[str]]:
    lk = load_lockerless_contract()
    all_ops = list(COTUTORIAL_OPERATIONS) + list(lk["operations"])
    uris: List[str] = []
    meta_by_uri: Dict[str, Dict[str, Any]] = {}
    catalog_lines: List[str] = []
    for op in all_ops:
        uri = str(op.get("uri") or "").strip()
        if not uri or uri in meta_by_uri:
            continue
        uris.append(uri)
        meta_by_uri[uri] = op
        nl = op.get("nl") or {}
        triggers = [*(nl.get("pl") or []), *(nl.get("en") or [])]
        catalog_lines.append(f"{op.get('id', '')} {uri} {op.get('summary', '')} {' '.join(str(t) for t in triggers)}")
        if len(uris) >= 255:
            break
    return uris, meta_by_uri, catalog_lines


def _risk_for_operation(op: Optional[Dict[str, Any]], uri: str) -> int:
    if op is None:
        return 2
    sec = op.get("secret_plane") or {}
    if sec.get("bus_policy") in ("refuse_ephemeral_guard", "ephemeral_secret") or bool(op.get("reveals")):
        return 3
    if any(tok in uri for tok in ("/delete", "/revoke", "secrets/put", "shares/open")):
        return 3
    if bool(op.get("mutates")):
        return 2
    return 1


_PL_FOLD_TABLE = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzacelnoszz")
_QUERY_STOPWORDS = frozenset(
    {
        "w", "z", "i", "o", "a", "u", "do", "na", "we", "ze", "od", "po", "za", "to", "czy", "ten", "ta", "te",
        "in", "of", "on", "at", "by", "or", "an", "the", "for", "from", "with", "into",
    }
)
_LOCKERLESS_QUERY_HINTS = frozenset({"lockerless", "sekret", "sekretow", "haslo", "hasla", "wpisy", "wpis", "lease", "share", "audyt", "audit", "approval", "akceptacj", "vault"})


def _fold_tokens(text: str) -> List[str]:
    cleaned = []
    for ch in (text or "").translate(_PL_FOLD_TABLE).lower():
        cleaned.append(ch if ch.isalnum() else " ")
    return [tok for tok in "".join(cleaned).split() if tok and tok not in _QUERY_STOPWORDS]


def _local_score_candidates(safe_query: str, uris: List[str], meta_by_uri: Dict[str, Dict[str, Any]], catalog_lines: List[str]) -> Tuple[str, Dict[str, float]]:
    if not uris:
        return "proc://cotutorial/health/query", {"proc://cotutorial/health/query": 1.0}

    q_toks = _fold_tokens(safe_query)
    q_stems = {t[:5] for t in q_toks if len(t) >= 3}
    wants_lockerless = any(any(h in t for h in _LOCKERLESS_QUERY_HINTS) for t in q_toks)

    raw_weights: List[float] = []
    for uri, line in zip(uris, catalog_lines):
        _idx, score = match_intent(safe_query, [line])
        weight = max(0.01, float(score))
        op = meta_by_uri.get(uri) or {}

        if wants_lockerless and uri.startswith("proc://lockerless/"):
            weight += 0.35

        op_toks = _fold_tokens(f"{op.get('id', '')} {uri} {line}")
        op_stems = {t[:5] for t in op_toks if len(t) >= 3}
        if q_stems and op_stems:
            overlap = len(q_stems & op_stems) / max(len(q_stems), 1)
            weight += 0.55 * overlap

        # Extra boost when plain NL trigger phrases or op id tokens match query tokens directly
        id_toks = set(_fold_tokens(str(op.get("id", "")).replace(".", " ")))
        if id_toks and id_toks & set(q_toks):
            weight += 0.25

        nl = op.get("nl") or {}
        for trig in (*(nl.get("pl") or []), *(nl.get("en") or [])):
            trig_s = str(trig)
            if "(?<" in trig_s or "[" in trig_s:
                continue
            t_toks = set(_fold_tokens(trig_s))
            if t_toks and t_toks.issubset(set(q_toks)):
                weight += 0.55
                break

        raw_weights.append(weight * weight)

    total = sum(raw_weights) or 1.0
    probs = {uri: round(w / total, 6) for uri, w in zip(uris, raw_weights)}
    best_uri = max(uris, key=lambda u: probs.get(u, 0.0))
    return best_uri, probs


def decide_action_uri(
    query: str,
    *,
    candidates: Optional[List[str]] = None,
    autonomy_mode: str = "confirm",
    base_url: Optional[str] = None,
    auth_key: Optional[str] = None,
    use_remote: bool = True,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Run System One single-pass typed URI decision (`choice`, `score`, `noul`) with Policy-DSL enforcement."""
    from cotutorial.oqllm_bridge import DEFAULT_LOCAL_OQLLM, resolve_oqllm_base, resolve_oqllm_token

    safe_query = redact_secrets(query or "")
    negated = detect_negation(safe_query)
    slots = extract_slots(safe_query)

    default_uris, meta_by_uri, default_lines = _candidate_index()
    if candidates:
        candidate_uris = [str(u).strip() for u in candidates if str(u).strip()][:255]
        candidate_lines = [f"{u} {meta_by_uri.get(u, {}).get('summary', '')}" for u in candidate_uris]
    else:
        candidate_uris = default_uris
        candidate_lines = default_lines

    selected_uri: str = ""
    risk_score: int = 2
    execution_allowed: bool = not negated
    probabilities: Dict[str, Any] = {}
    decision_source = "local-deterministic"
    decide_receipt_id: Optional[str] = None
    decision_model: Optional[str] = None
    remote_decision_source: Optional[str] = None

    effective_key = auth_key if auth_key is not None else resolve_oqllm_token()
    decide_env_base = os.environ.get("OQLLM_DECIDE_URL", "").strip()
    targets = _resolve_decide_targets(
        base_url,
        decide_env_base,
        effective_key,
        DEFAULT_LOCAL_OQLLM,
        resolve_oqllm_base(),
    ) if use_remote else []
    if targets:
        payload = {
            "timeout": max(15, min(int(round(timeout)), 120)),
            "keep_alive": 300,
            "state": {"query": safe_query, "slots": slots, "negated": negated, "autonomy_mode": autonomy_mode},
            "questions": [
                {"id": "action_uri", "type": "choice", "question": "Select canonical Action URI for query", "options": candidate_uris},
                {"id": "risk_score", "type": "score", "question": "Operational risk 1=read 2=mutate 3=secret-or-destructive", "options": ["1", "2", "3"]},
                {"id": "execution_allowed", "type": "noul", "question": "Is automatic execution safe and not negated by the user?", "options": ["true", "false"]},
            ],
        }
        encoded_payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        for url, target_key in targets:
            try:
                req = urllib.request.Request(
                    url,
                    data=encoded_payload,
                    headers=_cost_attribution_headers(target_key),
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    receipt_hdr = resp.headers.get("X-OQLLM-Receipt-Id")
                    remote = json.loads(resp.read().decode("utf-8"))
                answers = remote.get("answers") or {}
                cand_choice = str(answers.get("action_uri") or "")
                if cand_choice in candidate_uris:
                    selected_uri = cand_choice
                    decide_receipt_id = receipt_hdr
                    try:
                        risk_score = max(1, min(3, int(round(float(answers.get("risk_score", 2))))))
                    except (TypeError, ValueError):
                        risk_score = _risk_for_operation(meta_by_uri.get(selected_uri), selected_uri)
                    raw_exec = answers.get("execution_allowed")
                    if isinstance(raw_exec, bool):
                        execution_allowed = raw_exec
                    elif isinstance(raw_exec, str):
                        execution_allowed = raw_exec.strip().lower() in ("true", "1", "yes", "allow")
                    probabilities = dict(remote.get("probabilities") or {})
                    decision_source = "oqllm-decide"
                    decision_model = str(remote.get("model")) if remote.get("model") else None
                    remote_decision_source = str(remote.get("decision_source")) if remote.get("decision_source") else None
                    break
            except Exception:
                continue

    if not selected_uri:
        selected_uri, uri_probs = _local_score_candidates(safe_query, candidate_uris, meta_by_uri, candidate_lines)
        risk_score = _risk_for_operation(meta_by_uri.get(selected_uri), selected_uri)
        execution_allowed = not negated
        probabilities = {
            "action_uri": uri_probs,
            "risk_score": {str(i): (1.0 if i == risk_score else 0.0) for i in (1, 2, 3)},
            "execution_allowed": {"true": 0.0 if negated else 1.0, "false": 1.0 if negated else 0.0},
        }

    # NUL-020 deterministic cross-question Policy-DSL constraint enforcement
    blocked_by_constraint: Optional[str] = None
    if negated or not execution_allowed:
        execution_allowed = False
        blocked_by_constraint = "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"
    elif autonomy_mode == "suggest" and risk_score >= 2:
        execution_allowed = False
        blocked_by_constraint = "POLICY-AUTONOMY-SUGGEST-GATE"
    elif autonomy_mode == "confirm" and risk_score >= 3:
        execution_allowed = False
        blocked_by_constraint = "POLICY-AUTONOMY-CONFIRM-GATE"

    return {
        "schema": SYSTEM_ONE_DECISION_SCHEMA,
        "selected_uri": selected_uri,
        "risk_score": risk_score,
        "execution_allowed": execution_allowed,
        "blocked_by_constraint": blocked_by_constraint,
        "negated": negated,
        "slots": slots,
        "probabilities": probabilities,
        "decision_source": decision_source,
        "decide_receipt_id": decide_receipt_id,
        "decision_model": decision_model,
        "remote_decision_source": remote_decision_source,
    }


def enforce_secret_boundaries(tut: Tutorial) -> Tuple[Tutorial, List[Dict[str, Any]]]:
    """Static secret-boundary analyzer: demote unsafe machine secret steps to human boundaries (`CONF-11`)."""
    lk = load_lockerless_contract()
    refuse_uris = {
        str(op["uri"])
        for op in lk["operations"]
        if (op.get("secret_plane") or {}).get("bus_policy") == "refuse_ephemeral_guard" and op.get("uri")
    }
    adjustments: List[Dict[str, Any]] = []

    for step in tut.steps:
        kept_actions: List[Dict[str, Any]] = []
        removed_uris: List[str] = []
        for action in step.actions:
            uri = str(action.get("uri") or "").strip()
            if uri in refuse_uris:
                removed_uris.append(uri)
            else:
                kept_actions.append(action)

        hay = f"{step.id} {step.title} {step.description}".lower()
        keyword_hit = next((kw for kw in _HUMAN_BOUNDARY_KEYWORDS if kw in hay), None)
        if removed_uris:
            step.actions = kept_actions

        if step.actor == "machine" and (removed_uris or keyword_hit):
            reason = f"refuse_ephemeral_guard:{','.join(removed_uris)}" if removed_uris else f"human_secret_boundary:{keyword_hit}"
            step.actor = "human"
            step.kind = "manual"
            step.boundary_code = step.boundary_code or "secret_plane_human_boundary"
            if not step.bang_commands:
                step.bang_commands = ["lockerless put --name <entry> --origin <https://origin> --field <field>"]
            adjustments.append({"step_id": step.id, "reason": reason, "promoted_to": "human"})

    if adjustments:
        tut.plan_hash = ""
        tut.validate()
    return tut, adjustments
