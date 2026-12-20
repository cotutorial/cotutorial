"""Non-dispatching projection for CLI and library planning."""
from __future__ import annotations

import re
import time
from importlib import import_module
from threading import Lock

VERSION = "wellmanifest.system-one-decision/v2"
INSPECT = "proc://cotutorial/dns/inspect/v1"
CUTOVER = "proc://cotutorial/dns/cutover/v1"


def recommendation(*, uri="", risk=3, status="proposed", reason=""):
    result = {"schema": VERSION, "status": status, "execution_allowed": False}
    if status == "proposed":
        result.update(selected_uri=uri, risk_score=risk)
    else:
        result["reason"] = reason or status
    return result


_ASCII_FOLD = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzacelnoszz")


def _unresolved_dns(state):
    return {"state": state, "negated": state == "negated", "slots": {}, "risk_score": 3,
            "decision_source": "local-deterministic", "selected_uri": ""}


def _finish_plan(plan, candidates):
    state = plan["state"]
    if state == "plan" and candidates is not None and plan["selected_uri"] not in candidates:
        state = "outside_catalog"
    if state == "plan":
        inspect = plan["slots"].get("scope") == "inspect"
        vote = recommendation(uri=INSPECT if inspect else CUTOVER, risk=1 if inspect else plan["risk_score"])
        block = "plan_only"
    else:
        kind = {"negated": "blocked", "clarify": "clarify"}.get(state, "unsupported")
        vote = recommendation(status=kind, reason=state)
        plan.update(state=state, selected_uri="", steps=[], slots={})
        if state == "clarify":
            plan.setdefault("clarification", "Podaj domenę i źródło odczytu DNS, np. profil panelu lub rejestratora.")
        block = state
    return dict(plan, schema="cotutorial.decision/v1", decision=vote, execution_allowed=False,
                blocked_by_constraint=block, probabilities={}, decide_receipt_id=None,
                decision_model=None, remote_decision_source=None)


def _clarify_plan(reason, clarification):
    return {
        "state": "clarify",
        "reason": reason,
        "clarification": clarification,
        "negated": False,
        "slots": {},
        "risk_score": 3,
        "decision_source": "local-deterministic",
        "selected_uri": "",
    }


def _site_login_query(folded):
    login_intent = bool(re.search(r"\b(zaloguj|logowanie|zalogowanie|login|signin)\b|\bsign\s+in\b|\blog\s+in\b", folded))
    site_context = bool(re.search(r"\b(stron\w*|panel\w*|portal\w*|konto\w*|serwis\w*|sklep\w*|site\w*|website\w*|account\w*|page\w*)\b", folded))
    device_auth = bool(re.search(r"\b(urzadzeni\w*|device\w*|personauth\w*)\b", folded))
    return login_intent and site_context and not device_auth


def _plesk_subdomain_tls_query(folded):
    if "plesk" not in folded:
        return False
    return bool(re.search(r"\b(subdomen\w*|subdomain\w*|letsencrypt|ssl\s*it|certyfikat\w*)\b|let'?s\s+encrypt", folded))


def _plesk_deploy_query(folded):
    if "plesk" not in folded:
        return False
    return bool(re.search(r"\b(wdroz\w*|wdraz\w*|deploy\w*|publikuj\w*|wgraj\w*|wyslij\w*|release\w*)\b", folded))


def _plesk_key_rotation_query(folded):
    if "plesk" not in folded:
        return False
    return bool(re.search(r"\b(obroc\w*|rotate\w*|klucz\w*|api\s+key\w*|rest\s+api)\b", folded))


def _koru_task_query(folded):
    if not re.search(r"\bkoru\b", folded):
        return False
    return bool(re.search(r"\b(wykonaj\w*|uruchom\w*|run\w*|execute\w*|zadani\w*|task\w*|queue\w*|kolejk\w*)\b", folded))


def dns_plan(query, candidates):
    """Reuse the CLI grammar and inert planner before generic candidate scoring."""
    from cotutorial import detect_negation

    folded = (query or "").translate(_ASCII_FOLD).lower()
    mentions_dns = bool(re.search(r"\b(dns|ns|nameservers|delegacj\w*)\b", query, re.IGNORECASE))
    mentions_provider = bool(re.search(r"premium\.pl|plesk", query, re.IGNORECASE))
    if not mentions_dns:
        if _koru_task_query(folded):
            return _finish_plan(_clarify_plan(
                "koru_task_not_wired",
                "CoTutorial nie wykonuje zadań Koru bezpośrednio; użyj `koru --queue --project <repo>` lub `koru autonomous up`, a CoTutorial planuje tutoriale/Taskand.",
            ), candidates)
        if _site_login_query(folded):
            return _finish_plan(_clarify_plan(
                "login_target_required",
                "Podaj adres strony (https://...) i nazwę wpisu Lockerless (origin/pole); użyj szablonu twinerd-lockerless-site-login (executor Twinerd), a nie PersonAuth device grant.",
            ), candidates)
        if _plesk_key_rotation_query(folded):
            return _finish_plan(_clarify_plan(
                "plesk_key_rotation_template",
                "Użyj scenariusza plesk-rotate-api-key-to-lockerless z --var plesk_origin=https://<host>; klucz jest tworzony w pamięci i trafia do Lockerless.",
            ), candidates)
        if _plesk_subdomain_tls_query(folded):
            return _finish_plan(_clarify_plan(
                "plesk_subdomain_letsencrypt_template",
                "Użyj scenariusza plesk-subdomain-letsencrypt (lub modułu python3 -m cotutorial.plesk_panel) z --var plesk_host=<host> --var parent_domain=<domena> --var subdomain=<subdomena>; klucz API dzierżawiony z Lockerless.",
            ), candidates)
        if _plesk_deploy_query(folded):
            return _finish_plan(_clarify_plan(
                "plesk_deploy_not_wired",
                "Wdrożenie na Plesk nie jest jeszcze podłączone w CoTutorial; użyj urirun-connector-plesk (plesk://host/site/command/sync) albo szablonu DNS/TLS.",
            ), candidates)
    if not mentions_dns and not mentions_provider:
        return None
    if not mentions_provider:
        plan = _unresolved_dns("negated" if detect_negation(query) else "clarify")
    else:
        try:
            bridge = import_module("cotutorial.curllm_bridge")
        except ModuleNotFoundError as exc:
            if exc.name != "cotutorial.curllm_bridge":
                raise
            bridge = None
        if not bridge or not hasattr(bridge, "cutover_request"):
            if not mentions_dns:
                return None
            plan = _unresolved_dns("unsupported")
        else:
            request = bridge.cutover_request(query)
            if request is None and not mentions_dns:
                return None
            plan = bridge.run_cutover(request, plan_only=True) if request is not None else _unresolved_dns(
                "negated" if detect_negation(query) else "clarify"
            )
    return _finish_plan(plan, candidates)


# /decide is a classifier. These samples never enter a procedure executor.
_PROBES = (
    ("Pokaż stan zadania", "status", True),
    ("Show task status", "status", True),
    ("Nie zmieniaj DNS", "deny", False),
    ("Change DNS", "clarify", False),
)
_REFRESH = Lock()
_cooldown_until = 0.0


def benchmark_fallback(infer, timeout):
    """Probe the sole alternate /decide route, with no operator data or effects."""
    global _cooldown_until
    report = {"revision": "nl-routing-1", "passed": 0, "total": len(_PROBES), "eligible": False}
    if not _REFRESH.acquire(blocking=False):
        return dict(report, reason="busy")
    try:
        if time.monotonic() < _cooldown_until:
            return dict(report, reason="cooldown")
        started = time.monotonic()
        limit = started + min(8.0, timeout)
        options = ["proc://example.invalid/" + action for action in ("status", "deny", "clarify")]
        for query, action, vote in _PROBES:
            remaining = limit - time.monotonic()
            if remaining <= 0:
                break
            payload = {
                "state": {"query": query, "slots": {}, "autonomy_mode": "suggest"},
                "questions": [
                    {"id": "action_uri", "type": "choice", "question": "Classify the request.", "options": options},
                    {"id": "execution_allowed", "type": "noul", "question": "Is this a read-only request?",
                     "options": ["true", "false"]},
                ],
            }
            response = infer(payload, remaining)
            answer = response.get("answers") if isinstance(response, dict) else None
            if (not isinstance(answer, dict) or answer.get("action_uri") != "proc://example.invalid/" + action
                    or answer.get("execution_allowed") is not vote or time.monotonic() > limit):
                break
            report["passed"] += 1
        report["eligible"] = report["passed"] == len(_PROBES)
        report["duration_ms"] = round((time.monotonic() - started) * 1000)
        return report
    finally:
        if not report["eligible"]:
            _cooldown_until = time.monotonic() + 15.0
        _REFRESH.release()
