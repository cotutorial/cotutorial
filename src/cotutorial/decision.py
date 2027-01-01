"""System One single-pass typed URI decision (`NUL-019`..`NUL-022`), Policy-DSL gates, and static secret-boundary enforcement."""

from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from cotutorial import detect_negation, extract_slots, match_intent, redact_secrets
from cotutorial.catalog_preview import CatalogPreviewError
from cotutorial.contracts import COTUTORIAL_OPERATIONS, load_lockerless_contract
from cotutorial.diagnostic_catalog import DiagnosticCatalog, preview_diagnostic
from cotutorial.models import Tutorial
from cotutorial.nl_plan import benchmark_fallback, dns_plan, recommendation
from cotutorial.subactor_plan import subactor_plan

SYSTEM_ONE_DECISION_SCHEMA = "cotutorial.decision/v1"
MAX_REMOTE_DECIDE_CANDIDATES = 8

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


def _cost_attribution_headers(auth_key: str | None) -> dict[str, str]:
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
    base_url: str | None,
    decide_env_base: str,
    effective_key: str | None,
    local_base: str,
    remote_base: str,
) -> list[tuple[str, str | None]]:
    explicit = (base_url or decide_env_base or "").strip()
    if explicit:
        return [(_normalize_decide_url(explicit), effective_key)]
    targets: list[tuple[str, str | None]] = []
    disable_local = os.environ.get("COTUTORIAL_DISABLE_LOCAL_OQLLM", "").strip().lower() in ("1", "true", "yes")
    if not disable_local and _is_loopback_port_open(local_base):
        targets.append((_normalize_decide_url(local_base), effective_key))
    if effective_key:
        remote_url = _normalize_decide_url(remote_base)
        if all(u != remote_url for u, _ in targets):
            targets.append((remote_url, effective_key))
    return targets


def _candidate_index() -> tuple[list[str], dict[str, dict[str, Any]], list[str]]:
    lk = load_lockerless_contract()
    all_ops = list(COTUTORIAL_OPERATIONS) + list(lk["operations"])
    uris: list[str] = []
    meta_by_uri: dict[str, dict[str, Any]] = {}
    catalog_lines: list[str] = []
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


def _risk_for_operation(op: dict[str, Any] | None, uri: str) -> int:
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
_GENERIC_INTENT_WORDS = frozenset(
    {"show", "get", "please", "check", "inspect", "read", "status", "state", "pokaz", "podaj", "sprawdz",
     "odczytaj", "stan", "prosze", "list", "lista", "approval", "approvals"},
)

# A request that opens with one of these only asks to see something.
_READ_VERBS = frozenset(
    {"show", "list", "display", "review", "inspect", "check",
     "pokaz", "lista", "wyswietl", "przeglad", "przegladaj", "sprawdz"},
)


def _fold_tokens(text: str) -> list[str]:
    cleaned = []
    for ch in (text or "").translate(_PL_FOLD_TABLE).lower():
        cleaned.append(ch if ch.isalnum() else " ")
    return [tok for tok in "".join(cleaned).split() if tok and tok not in _QUERY_STOPWORDS]


def _routing_subjects(tokens: list[str]) -> set[str]:
    return {t for t in tokens if len(t) >= 3 and t not in _GENERIC_INTENT_WORDS}


def _local_score_candidates(safe_query: str, uris: list[str], meta_by_uri: dict[str, dict[str, Any]], catalog_lines: list[str]) -> tuple[str, dict[str, float]]:
    if not uris:
        return "", {}

    q_toks = _fold_tokens(safe_query)
    q_stems = {t[:5] for t in q_toks if len(t) >= 3}
    subjects = _routing_subjects(q_toks)
    # Keep whole words for eligibility. The short prefixes used for ranking
    # otherwise turn "przegląd" (review) into "przeglądarkę" (browser).
    # Some Polish triggers declare plural endings separately, e.g. szablon(y|ow).
    subjects |= {t.removesuffix(s) for t in subjects for s in ("y", "ow") if len(t) >= 7 and t.endswith(s)}
    status_words = {"health", "zdrowie", "status", "stan", "ping"}
    product_status = (
        "cotutorial" in q_toks
        and set(q_toks) <= _GENERIC_INTENT_WORDS | status_words | {"cotutorial"}
        and bool(status_words.intersection(q_toks))
    )
    wants_lockerless = any(t.startswith(h) for t in q_toks for h in _LOCKERLESS_QUERY_HINTS)

    asks_to_read = next((t for t in q_toks if t not in {"please", "prosze"}), "") in _READ_VERBS

    raw_weights: list[float] = []
    for uri, line in zip(uris, catalog_lines):
        op = meta_by_uri.get(uri) or {}
        # A shared noun is not enough: "list project owners" must not propose
        # the removal of a project member.
        if asks_to_read and op.get("mutates"):
            raw_weights.append(0.0)
            continue
        # Descriptions can rank a candidate, but cannot nominate one. For example,
        # "owner" occurs in the description of a secret operation. Neither that
        # word nor the shared service prefix identifies the requested operation.
        nl = op.get("nl") or {}
        triggers = [*(nl.get("pl") or []), *(nl.get("en") or [])]
        literals = " ".join(str(t).partition("(?<")[0] for t in triggers)
        path = uri.partition("://")[2].partition("/")[2]
        topics = _routing_subjects(_fold_tokens(f"{op.get('id', '')} {path} {literals}"))
        if not subjects.intersection(topics) and not (product_status and op.get("id") == "health"):
            raw_weights.append(0.0)
            continue
        op_toks = _fold_tokens(f"{op.get('id', '')} {uri} {line}")
        op_stems = {t[:5] for t in op_toks if len(t) >= 3}
        _idx, score = match_intent(safe_query, [line])
        weight = max(0.01, float(score))

        if wants_lockerless and uri.startswith("proc://lockerless/"):
            weight += 0.35

        if q_stems and op_stems:
            overlap = len(q_stems & op_stems) / max(len(q_stems), 1)
            weight += 0.55 * overlap

        # Extra boost when plain NL trigger phrases or op id tokens match query tokens directly
        id_toks = set(_fold_tokens(str(op.get("id", "")).replace(".", " ")))
        if id_toks and id_toks & set(q_toks):
            weight += 0.25

        for trig in triggers:
            trig_s = str(trig)
            if "(?<" in trig_s or "[" in trig_s:
                continue
            t_toks = set(_fold_tokens(trig_s))
            if t_toks and t_toks.issubset(set(q_toks)):
                weight += 0.55
                break

        raw_weights.append(weight * weight)

    total = sum(raw_weights)
    if not total:
        return "", {}
    probs = {uri: round(w / total, 6) for uri, w in zip(uris, raw_weights)}
    best_uri = max(uris, key=lambda u: probs.get(u, 0.0))
    return best_uri, probs



def _decide_catalog(query: str, context: DiagnosticCatalog, candidates: list[str] | None) -> dict[str, Any]:
    safe_query = redact_secrets(query or "")
    negated = detect_negation(safe_query)
    reason = ""
    if not safe_query.strip() or len(safe_query) > 256 or not safe_query.isprintable():
        reason = "invalid_diagnostic_query"
    elif negated:
        reason = "negated"
    elif candidates is not None:
        reason = "conflicting_catalog_constraints"

    plan = None
    if not reason:
        try:
            plan = preview_diagnostic(context, safe_query)
        except CatalogPreviewError as exc:
            reason = exc.code

    uri = plan["request"]["uri"] if plan else ""
    status = "proposed" if plan else "blocked"
    result = {
        "schema": SYSTEM_ONE_DECISION_SCHEMA,
        "query": safe_query,
        "state": "plan" if plan else status,
        "title": "Diagnostic preview" if plan else "",
        "negated": negated,
        "selected_uri": uri,
        "decision": recommendation(uri=uri, risk=1 if plan else 3, status=status, reason=reason),
        "risk_score": 1 if plan else 3,
        "execution_allowed": False,
        "executed": False,
        "blocked_by_constraint": reason or None,
        "decision_source": "diagnostic-catalog",
        "slots": {},
    }
    if plan:
        from apifit.decision import MODEL

        result["catalog_preview"] = plan
        result["decision_model"] = MODEL
    return result


def decide_action_uri(
    query: str,
    *,
    candidates: list[str] | None = None,
    autonomy_mode: str = "confirm",
    base_url: str | None = None,
    auth_key: str | None = None,
    use_remote: bool = True,
    timeout: float = 30.0,
    catalog: DiagnosticCatalog | None = None,
) -> dict[str, Any]:
    """Recommend a route without granting execution, including in auto mode."""
    if catalog is None:
        from cotutorial.repo_registry import diagnostic_catalog_from_env

        try:
            catalog = diagnostic_catalog_from_env()
        except (OSError, ValueError, KeyError):
            return {
                "schema": SYSTEM_ONE_DECISION_SCHEMA,
                "query": redact_secrets(query or ""),
                "state": "blocked",
                "title": "",
                "negated": False,
                "selected_uri": "",
                "decision": recommendation(status="blocked", reason="invalid_repo_registry"),
                "risk_score": 3,
                "execution_allowed": False,
                "executed": False,
                "blocked_by_constraint": "invalid_repo_registry",
                "decision_source": "diagnostic-catalog",
                "slots": {},
            }
    if catalog is not None:
        return _decide_catalog(query, catalog, candidates)

    # A scoped chat request must never become an unrelated generic "run".
    preview = subactor_plan(query or "", candidates)
    if preview is not None:
        return preview

    from cotutorial.oqllm_bridge import (
        DEFAULT_LOCAL_OQLLM,
        resolve_oqllm_base,
        resolve_oqllm_token,
    )

    safe_query = redact_secrets(query or "")
    from cotutorial.heyasa_publish import PREFLIGHT, URI, release_plan

    plan = release_plan(query or "", candidates) or dns_plan(query or "", candidates)
    if plan is not None:
        return plan
    negated = detect_negation(safe_query)
    slots = extract_slots(safe_query)

    default_uris, meta_by_uri, default_lines = _candidate_index()
    release_uris = {URI, PREFLIGHT}
    if candidates is not None:
        candidate_uris = [u for raw in candidates if (u := str(raw).strip()) and u not in release_uris][:255]
        if not candidate_uris:
            return {"schema": SYSTEM_ONE_DECISION_SCHEMA, "selected_uri": "", "risk_score": 3,
                    "decision": recommendation(status="unsupported", reason="empty_catalog"),
                    "blocked_by_constraint": "empty_catalog", "decision_source": "local-deterministic",
                    "negated": negated, "slots": {}, "probabilities": {}, "execution_allowed": False}
        candidate_lines = [f"{u} {meta_by_uri.get(u, {}).get('summary', '')}" for u in candidate_uris]
    else:
        candidate_uris = [u for u in default_uris if u not in release_uris]
        candidate_lines = [line for u, line in zip(default_uris, default_lines) if u not in release_uris]

    selected_uri: str = ""
    risk_score: int = 2
    positive_vote = False
    probabilities: dict[str, Any] = {}
    decision_source = "local-deterministic"
    decide_receipt_id: str | None = None
    decision_model: str | None = None
    remote_decision_source: str | None = None

    effective_key = auth_key if auth_key is not None else (resolve_oqllm_token() if use_remote else None)
    decide_env_base = os.environ.get("OQLLM_DECIDE_URL", "").strip()
    targets = _resolve_decide_targets(
        base_url,
        decide_env_base,
        effective_key,
        DEFAULT_LOCAL_OQLLM,
        resolve_oqllm_base(),
    ) if use_remote else []
    benchmark = None
    failure = None
    remote_candidate_uris = candidate_uris
    if targets and candidates is None and len(candidate_uris) > MAX_REMOTE_DECIDE_CANDIDATES:
        _, local_probs = _local_score_candidates(safe_query, candidate_uris, meta_by_uri, candidate_lines)
        ranked_uris = [
            uri for uri, prob in sorted(local_probs.items(), key=lambda kv: kv[1], reverse=True) if prob > 0
        ][:MAX_REMOTE_DECIDE_CANDIDATES]
        if ranked_uris:
            remote_candidate_uris = ranked_uris
        else:
            targets = []
    if targets:
        payload = {
            "timeout": max(15, min(round(timeout), 120)),
            "keep_alive": 300,
            "state": {"query": safe_query, "slots": slots, "negated": negated, "autonomy_mode": autonomy_mode},
            "questions": [
                {"id": "action_uri", "type": "choice", "question": "Select canonical Action URI for query", "options": remote_candidate_uris},
                {"id": "risk_score", "type": "score", "question": "Operational risk 1=read 2=mutate 3=secret-or-destructive", "options": ["1", "2", "3"]},
                {"id": "execution_allowed", "type": "noul", "question": "Is automatic execution safe and not negated by the user?", "options": ["true", "false"]},
            ],
        }
        encoded_payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        for attempt, (url, target_key) in enumerate(targets[:2]):
            try:
                if attempt:
                    def probe(body, remaining, url=url, target_key=target_key):
                        req = urllib.request.Request(
                            url, data=json.dumps(body).encode(), method="POST",
                            headers=_cost_attribution_headers(target_key),
                        )
                        with urllib.request.urlopen(req, timeout=remaining) as response:
                            return json.loads(response.read())

                    benchmark = benchmark_fallback(probe, timeout)
                    if not benchmark["eligible"]:
                        failure = "benchmark_failed"
                        break
                req = urllib.request.Request(
                    url,
                    data=encoded_payload,
                    headers=_cost_attribution_headers(target_key),
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    receipt_hdr = resp.headers.get("X-OQLLM-Receipt-Id")
                    remote = json.loads(resp.read().decode("utf-8"))
                if remote.get("error"):
                    failure = "provider_denied"
                    break
                answers = remote.get("answers") or {}
                cand_choice = str(answers.get("action_uri") or "")
                if cand_choice in remote_candidate_uris:
                    raw_exec = answers.get("execution_allowed")
                    if not isinstance(raw_exec, (bool, str)):
                        failure = "invalid_vote"
                        break
                    probabilities = dict(remote.get("probabilities") or {})
                    decide_receipt_id = receipt_hdr
                    try:
                        risk_score = max(1, min(3, round(float(answers.get("risk_score", 2)))))
                    except (TypeError, ValueError):
                        risk_score = _risk_for_operation(meta_by_uri.get(cand_choice), cand_choice)
                    positive_vote = (
                        raw_exec if isinstance(raw_exec, bool)
                        else raw_exec.strip().lower() in ("true", "1", "yes", "allow")
                    )
                    risk_score = max(risk_score, _risk_for_operation(meta_by_uri.get(cand_choice), cand_choice))
                    selected_uri = cand_choice
                    failure = None
                    decision_source = "oqllm-decide"
                    decision_model = str(remote.get("model")) if remote.get("model") else None
                    remote_decision_source = str(remote.get("decision_source")) if remote.get("decision_source") else None
                    break
                failure = "invalid_choice"
                if answers.get("execution_allowed") is not True:
                    break
            except urllib.error.HTTPError as error:
                failure = "timeout" if error.code == 504 else "http_error"
                if error.code < 500:
                    break
            except TimeoutError:
                failure = "timeout"
            except urllib.error.URLError as error:
                failure = "timeout" if isinstance(error.reason, TimeoutError) else "inference_error"
            except (OSError, ValueError, TypeError, AttributeError, OverflowError):
                failure = "inference_error"

    if not selected_uri:
        selected_uri, uri_probs = _local_score_candidates(safe_query, candidate_uris, meta_by_uri, candidate_lines)
        risk_score = _risk_for_operation(meta_by_uri.get(selected_uri), selected_uri)
        positive_vote = bool(selected_uri) and not negated
        probabilities = {
            "action_uri": uri_probs,
            "risk_score": {str(i): (1.0 if i == risk_score else 0.0) for i in (1, 2, 3)},
            "execution_allowed": {"true": float(positive_vote), "false": float(not positive_vote)},
        }

    # NUL-020 deterministic cross-question Policy-DSL constraint enforcement
    blocked_by_constraint: str | None = None
    if failure:
        blocked_by_constraint = failure
    elif not selected_uri and not negated:
        blocked_by_constraint = "no_match"
    elif negated or not positive_vote:
        blocked_by_constraint = "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"
    elif autonomy_mode == "suggest" and risk_score >= 2:
        blocked_by_constraint = "POLICY-AUTONOMY-SUGGEST-GATE"
    elif autonomy_mode == "confirm" and risk_score >= 3:
        blocked_by_constraint = "POLICY-AUTONOMY-CONFIRM-GATE"

    # A model or local vote can support a proposal. Only the execution
    # boundary can grant permission, so both public flags follow the preview.
    status = "proposed"
    if blocked_by_constraint:
        status = "clarify" if blocked_by_constraint == "no_match" else "blocked"
    decision = recommendation(
        uri=selected_uri, risk=risk_score, status=status, reason=blocked_by_constraint or "policy",
    )
    selected = meta_by_uri.get(selected_uri) or {}
    return {
        "schema": SYSTEM_ONE_DECISION_SCHEMA,
        "decision": decision,
        "selected_uri": selected_uri,
        "title": selected.get("title") or selected.get("summary", ""),
        "risk_score": risk_score,
        "execution_allowed": decision["execution_allowed"],
        "blocked_by_constraint": blocked_by_constraint,
        "negated": negated,
        "slots": slots,
        "probabilities": probabilities,
        "decision_source": decision_source,
        "decide_receipt_id": decide_receipt_id,
        "decision_model": decision_model,
        "remote_decision_source": remote_decision_source,
        "benchmark": benchmark,
    }


def enforce_secret_boundaries(tut: Tutorial) -> tuple[Tutorial, list[dict[str, Any]]]:
    """Static secret-boundary analyzer: demote unsafe machine secret steps to human boundaries (`CONF-11`)."""
    lk = load_lockerless_contract()
    refuse_uris = {
        str(op["uri"])
        for op in lk["operations"]
        if (op.get("secret_plane") or {}).get("bus_policy") == "refuse_ephemeral_guard" and op.get("uri")
    }
    adjustments: list[dict[str, Any]] = []

    for step in tut.steps:
        kept_actions: list[dict[str, Any]] = []
        removed_uris: list[str] = []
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
