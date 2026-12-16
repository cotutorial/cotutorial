"""Public checks for the registered Heyasa² host. No shell, redirects or user-supplied URLs."""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import socket
import ssl
import time
from datetime import datetime, timezone

from cotutorial.nl_plan import recommendation

HOST = "apk.heyasa.com"
TEMPLATE = "heyasa2-release"
URI = "proc://cotutorial/heyasa/status/v1"
URN = "urn:heyasa:cotutorial:site:apk.heyasa.com"
ENDPOINT = "heyasa.status"
LIMIT = 65536
_TARGET = re.compile(r"\bheyasa\s*(?:2|²)\b|apk\.heyasa\.com", re.I)
_DOMAIN = re.compile(r"[\w-]+(?:\.[\w-]+)+", re.I)
_READ = re.compile(r"\b(sprawd\w*|zweryfik\w*|zbadaj|status|stan|diagnos\w*|czy działa|czy dziala|check|verify|inspect|is .* live)\b")
_WRITE = re.compile(r"\b(opublikuj|publikuj|wdro[żz](?:y[ćc]|aj)?|wgraj|zmie[ńn]\w*|usu[ńn]\w*|uruchom|zainstaluj|restart\w*|deploy|publish|install|delete|change|update|activate|remove)\b")
_DENY = re.compile(r"\b(nie|nigdy|never|no|not|don['’]t|stop|anuluj|cancel)\b")


def release_plan(query, candidates=None):
    text = query.casefold()
    if not _TARGET.search(text):
        return None
    from cotutorial.oqllm_bridge import get_template
    tpl = get_template(TEMPLATE)
    domains = _DOMAIN.findall(text)
    state, reason = "plan", "plan_only"
    if _DENY.search(text):
        state, reason = "blocked", "negated"
    elif any(d != HOST for d in domains) or re.search(r"@|:(?!//|\s)|://(?!apk\.heyasa\.com(?:/|\s|$))", text):
        state, reason = "clarify", "target_mismatch"
    elif _WRITE.search(text):
        state, reason = "blocked", "deployment_requires_controller"
    elif not _READ.search(text):
        state, reason = "clarify", "intent_required"
    elif candidates is not None and URI not in candidates:
        state, reason = "unsupported", "outside_catalog"
    proposed = state == "plan"
    handoff = {}
    if reason == "deployment_requires_controller":
        handoff = {
            "host": HOST, "preserve": "app.heyasa.com",
            "requirements": [
                "Verify the reviewed artifact and its SHA256SUMS outside the document root.",
                "Check the dedicated confidential PersonAuth device client apk-heyasa-com.",
                "Check the heyasa-apk service account, Unix socket, TLS vhost and rollback target.",
                "Activate only through the deployment controller and repeat the public checks.",
                "Verify sign-in, sign-out and isolation of two test accounts.",
            ],
        }
    return {
        "schema": "cotutorial.decision/v1", "state": state,
        "matched_template": TEMPLATE, "template_id": TEMPLATE, "title": tpl["title"],
        "decision": recommendation(uri=URI, risk=1, status="proposed" if proposed else state, reason=reason),
        "risk_score": 1 if proposed else 3, "selected_uri": URI if proposed else "",
        "negated": reason == "negated", "execution_allowed": False,
        "blocked_by_constraint": reason, "decision_source": "local-deterministic",
        "slots": {"host": HOST} if proposed else {},
        "steps": [s["id"] for s in tpl["steps"]] if proposed or reason == "deployment_requires_controller" else [],
        **({"handoff": handoff} if handoff else {}),
        "resource_urn": URN, "probabilities": {}, "decision_model": None,
        "decide_receipt_id": None, "remote_decision_source": None,
    }


def _fetch(path):
    conn = http.client.HTTPSConnection(HOST, timeout=4, context=ssl.create_default_context())
    try:
        conn.request("GET", path, headers={"Accept-Encoding": "identity", "Connection": "close"})
        res = conn.getresponse()
        body = res.read(LIMIT + 1) if res.status == 200 and path != "/private/book" else b""
        return res.status, body
    finally:
        conn.close()


def inspect_release(protocol="cli"):
    """Read only fixed public routes. Never log response bodies, cookies or identities."""
    start = time.monotonic()
    checks = {"dns": "unknown", "tls": "unknown", "login": "unknown",
              "health": "unknown", "private": "unknown"}
    codes = {}
    failed = ""
    try:
        if not socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM):
            raise socket.gaierror()
        checks["dns"] = "passed"
        code, page = _fetch("/")
        checks["tls"] = "passed"
        codes["login"] = code
        if b"Domain Default page" in page:
            checks["login"] = "plesk_default"
        else:
            signed_out = all(marker in page for marker in (b"Zaloguj przez PersonAuth", b"/login.js", b'id="start"'))
            checks["login"] = "passed" if signed_out and code == 200 and len(page) <= LIMIT else "wrong_page"
        code, raw = _fetch("/api/health")
        codes["health"] = code
        try:
            health = json.loads(raw) if code == 200 and len(raw) <= LIMIT else None
        except (ValueError, RecursionError):
            health = None
        healthy = (isinstance(health, dict) and health.get("ok") is True
                   and health.get("private") is True and health.get("urn") == "urn:heyasa:app:heyasa2")
        checks["health"] = "passed" if healthy else "invalid"
        code, _ = _fetch("/private/book")
        codes["private"] = code
        checks["private"] = "passed" if code == 401 else "unexpected_status"
    except socket.gaierror:
        checks["dns"] = "failed"
        failed = "dns_failed"
    except ssl.SSLError:
        checks["tls"] = "failed"
        failed = "tls_failed"
    except (OSError, http.client.HTTPException):
        failed = "https_unavailable"
    ok = all(v == "passed" for v in checks.values())
    state = failed or ("public_checks_passed" if ok else "activation_pending")
    result = {
        "success": ok, "endpointId": ENDPOINT, "protocol": protocol,
        "timestamp": datetime.now(timezone.utc).isoformat(), "latencyMs": round((time.monotonic()-start)*1000),
        "data": {"host": HOST, "uri": URI, "urn": URN, "state": state, "checks": checks,
                 "http": codes, "authenticated_session": "not_tested"},
    }
    if not ok:
        result["error"] = {"code": state, "message": "Public readiness has not been verified."}
    result["data"]["evidence_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result
