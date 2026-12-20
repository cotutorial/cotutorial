"""Local package integrity and public readiness checks for the registered Heyasa² host."""
from __future__ import annotations

import gzip
import hashlib
import http.client
import io
import json
import re
import socket
import ssl
import tarfile
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

from cotutorial import heyasa_worker
from cotutorial.nl_plan import recommendation

HOST = "apk.heyasa.com"
TEMPLATE = "heyasa2-release"
URI = "proc://cotutorial/heyasa/status/v1"
URN = "urn:heyasa:cotutorial:site:apk.heyasa.com"
ENDPOINT = "heyasa.status"
LIMIT = 65536
PREFLIGHT = "proc://cotutorial/heyasa/preflight/v1"
LOCAL_TEMPLATE = "heyasa2-preflight"
_PACKAGE = re.compile(r"\b(pakiet\w*|artefakt\w*|preflight|artifact|package|binding|powiązani\w*|powiazani\w*|sha256sums?)\b")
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
    local = bool(_PACKAGE.search(text))
    slots = {"host": HOST}
    if local:
        deploy = re.search(r"\b(preflight|binding|powi[ąa]zani\w*|wdro[żz]eni\w*|deployment)\b", text)
        slots["scope"] = "deployment" if deploy else "package"
    uri, template = (PREFLIGHT, LOCAL_TEMPLATE) if local else (URI, TEMPLATE)
    tpl = get_template(template)
    domains = _DOMAIN.findall(text)
    state, reason = "plan", "plan_only"
    if _DENY.search(text):
        state, reason = "blocked", "negated"
    elif any(d != HOST for d in domains) or re.search(r"@|:(?!//|\s)|://(?!apk\.heyasa\.com(?:/|\s|$))", text):
        state, reason = "clarify", "target_mismatch"
    elif _WRITE.search(text):
        state, reason = "blocked", "deployment_requires_controller"
    elif not _READ.search(text) and "preflight" not in text.split():
        state, reason = "clarify", "intent_required"
    elif candidates is not None and uri not in candidates:
        state, reason = "unsupported", "outside_catalog"
    proposed = state == "plan"
    if proposed:
        from cotutorial.contracts import COTUTORIAL_OPERATIONS
        op = next(op for op in COTUTORIAL_OPERATIONS if op["uri"] == uri)
        tool = {"name": op["mcp"], "arguments": {a["name"]: slots[a["name"]] for a in op["args"]}}
    handoff = {}
    if reason == "deployment_requires_controller":
        handoff = {
            "host": HOST, "preserve": "app.heyasa.com",
            "checks": [PREFLIGHT, URI],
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
        "matched_template": template, "template_id": template, "title": tpl["title"],
        "decision": recommendation(uri=uri, risk=1, status="proposed" if proposed else state, reason=reason),
        "risk_score": 1 if proposed else 3, "selected_uri": uri if proposed else "",
        "negated": reason == "negated", "execution_allowed": False,
        "blocked_by_constraint": reason, "decision_source": "local-deterministic",
        "slots": slots if proposed else {},
        "steps": [s["id"] for s in tpl["steps"]] if proposed or reason == "deployment_requires_controller" else [],
        **({"handoff": handoff} if handoff else {}),
        **({"next_tool": tool} if proposed else {}),
        "resource_urn": URN, "probabilities": {}, "decision_model": None,
        "decide_receipt_id": None, "remote_decision_source": None,
    }


def _fetch(path):
    conn = http.client.HTTPSConnection(HOST, timeout=4, context=ssl.create_default_context())
    try:
        conn.request("GET", path, headers={
            "Accept-Encoding": "identity", "Connection": "close", "Cache-Control": "no-cache, no-store",
        })
        res = conn.getresponse()
        body = res.read(LIMIT + 1) if res.status == 200 and path in ("/", "/api/health") else b""
        names = ("Content-Type", "Cache-Control", "Age", heyasa_worker.HEADER, "Last-Modified")
        # getheader joins duplicate fields. A joined digest will fail the strict check.
        return res.status, body, {k: v for k in names if (v := res.getheader(k)) is not None}
    finally:
        conn.close()


def _check_response(name, code, body):
    if name == "private":
        return "passed" if code == 401 else "unexpected_status"
    if name == "login":
        if b"Domain Default page" in body:
            return "plesk_default"
        markers = (b"Zaloguj przez PersonAuth", b"/login.js", b'id="start"')
        signed_out = code == 200 and len(body) <= LIMIT and all(marker in body for marker in markers)
        return "passed" if signed_out else "wrong_page"
    try:
        health = json.loads(body) if code == 200 and len(body) <= LIMIT else None
    except (ValueError, RecursionError):
        health = None
    healthy = (isinstance(health, dict) and health.get("ok") is True
               and health.get("private") is True and health.get("urn") == "urn:heyasa:app:heyasa2")
    return "passed" if healthy else "invalid"


def inspect_release(protocol="cli", *, require_version=False):
    """Read only fixed public routes. Never log response bodies, cookies or identities."""
    start = time.monotonic()
    checks = {"dns": "unknown", "tls": "unknown", "login": "unknown",
              "health": "unknown", "private": "unknown"}
    codes = {}
    failed = ""
    health = None
    try:
        if not socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM):
            raise socket.gaierror()
        checks["dns"] = "passed"
    except socket.gaierror:
        checks["dns"] = "failed"
        failed = "dns_failed"

    if not failed:
        for name, path in (("login", "/"), ("health", "/api/health"), ("private", "/private/book")):
            try:
                code, body, headers = _fetch(path)
            except ssl.SSLError:
                checks[name] = "tls_failed"
                checks["tls"] = "failed"
                failed = "tls_failed"
                break
            except (OSError, http.client.HTTPException):
                # DNS above is a point-in-time observation. Preserve it and
                # continue checking the other routes after a transport error.
                checks[name] = "https_unavailable"
                failed = "https_unavailable"
                continue
            checks["tls"] = "passed"
            codes[name] = code
            checks[name] = _check_response(name, code, body)
            if name == "health" and checks[name] == "passed":
                health = (body, headers)
    ok = all(v == "passed" for v in checks.values())
    state = failed or ("public_checks_passed" if ok else "activation_pending")
    result = {
        "success": ok, "endpointId": ENDPOINT, "protocol": protocol,
        "timestamp": datetime.now(timezone.utc).isoformat(), "latencyMs": round((time.monotonic()-start)*1000),
        "data": {"host": HOST, "uri": URI, "urn": URN, "state": state, "checks": checks,
                 "http": codes, "authenticated_session": "not_tested"},
    }
    if protocol in ("cli", "mcp"):
        worker = heyasa_worker.inspect_worker(HOST, health, _fetch, _read_file)
        result["data"]["worker"] = worker
        if ok and require_version and worker["state"] != "worker_verified":
            result["success"] = False
            result["data"]["state"] = worker["state"]
            result["error"] = {"code": worker["state"], "message": "Running release has not been verified."}
    if not ok:
        result["error"] = {"code": state, "message": "Public readiness has not been verified."}
    result["data"]["evidence_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def _read_file(path, limit):
    """Only operator-configured regular files. Never accept a path over MCP."""
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("invalid file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("size limit")
    return raw


def _package_files(profile):
    """Verify a pinned archive and every member in memory without extraction."""
    raw = _read_file(profile["artifact"], 8 << 20)
    if hashlib.sha256(raw).hexdigest() != profile["sha256"]:
        raise ValueError("archive mismatch")
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        unpacked = stream.read((16 << 20) + 1)
    if len(unpacked) > 16 << 20:
        raise ValueError("archive size limit")
    hashes = {}
    manifest = None
    with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as archive:
        for i, member in enumerate(archive):
            parts = member.name.split("/")
            if i >= 1024 or parts[0] != "private" or any(p in (".", "..", "") for p in parts):
                raise ValueError("bad member")
            if member.isdir():
                continue
            if len(parts) < 2 or not member.isfile() or member.issparse() or member.size < 0:
                raise ValueError("bad entry")
            name = member.name[len("private/"):]
            content = archive.extractfile(member).read()
            if name == "SHA256SUMS":
                if manifest is not None or hashlib.sha256(content).hexdigest() != profile["manifestSha"]:
                    raise ValueError("bad manifest")
                manifest = content.decode("utf-8").splitlines()
            elif name in hashes:
                raise ValueError("duplicate entry")
            else:
                hashes[name] = hashlib.sha256(content).hexdigest()
    required = {"host.py", "heyasa-apk.service", "heyasa-apk.socket", "proxy.conf", "login.html"}
    if not manifest or not required.issubset(hashes) or len(manifest) != len(hashes):
        raise ValueError("incomplete package")
    expected = {f"{digest}  {name}" for name, digest in hashes.items()}
    if expected != set(manifest):
        raise ValueError("file mismatch")
    return len(hashes)


def _binding_status(profile):
    registry = json.loads(_read_file(profile["registry"], 4 << 20))
    if (not isinstance(registry, dict) or registry.get("schema") != "subactor.deployment-bindings/v1"
            or not isinstance(registry.get("bindings"), list)):
        raise ValueError("bad registry")
    found = []
    for row in registry["bindings"]:
        if not isinstance(row, dict) or not isinstance(row.get("target"), dict):
            raise ValueError("bad binding")
        if row.get("environment") == "production" and row["target"].get("domain") == HOST:
            found.append(row)
    if not found:
        return "missing"
    if len(found) > 1:
        return "ambiguous"
    if found[0].get("connector_uri") == "plesk://host/site/command/sync":
        return "site_sync_only"
    return "requires_controller_review"


def preflight(protocol="cli", *, scope="deployment"):
    """Inspect local evidence only. Never infer identity provisioning or deployment authority."""
    from cotutorial.auth import config_dir

    if scope not in ("package", "deployment"):
        raise ValueError("Invalid scope")
    started = time.monotonic()
    checks = {"package": "unknown"}
    if scope == "deployment":
        checks.update(binding="unknown", personauth="not_tested")
    data = {"host": HOST, "uri": PREFLIGHT, "urn": URN, "checks": checks, "scope": scope,
            "execution_allowed": False}
    errors = (OSError, EOFError, ValueError, TypeError, KeyError, tarfile.TarError, zlib.error, RecursionError)
    try:
        profile = json.loads(_read_file(config_dir() / "heyasa2-release.json", LIMIT))
        if not isinstance(profile, dict) or profile.get("target") != HOST:
            raise ValueError("wrong host")
    except errors:
        state = "profile_required"
        message = "Brakuje poprawnego profilu heyasa2-release.json dla apk.heyasa.com."
    else:
        try:
            data["files_verified"] = _package_files(profile)
            checks["package"] = "passed"
            data["artifact_sha256"] = profile["sha256"]
            data["manifest_sha256"] = profile["manifestSha"]
        except errors:
            checks["package"] = "invalid"
        if scope == "package":
            state, message = "package_verified", ""
        else:
            try:
                checks["binding"] = _binding_status(profile)
            except errors:
                checks["binding"] = "invalid"
            state = "binding_" + checks["binding"]
            message = {
                "missing": "Brak wpisu produkcyjnego dla apk.heyasa.com w lokalnym rejestrze.",
                "ambiguous": "Rejestr zawiera kilka wpisów produkcyjnych dla apk.heyasa.com.",
                "invalid": "Nie udało się odczytać rejestru wdrożeń.",
                "site_sync_only": "Synchronizacja plików nie uruchomi usługi z gniazdem Unix.",
                "requires_controller_review": "Kontroler musi potwierdzić usługę, gniazdo i klienta PersonAuth.",
            }[checks["binding"]]
        if checks["package"] != "passed":
            state, message = "package_invalid", "Nie potwierdzono integralności pakietu Heyasa²."
    data["state"] = state
    result = {"success": state == "package_verified", "endpointId": "heyasa.preflight", "protocol": protocol,
              "timestamp": datetime.now(timezone.utc).isoformat(),
              "latencyMs": round((time.monotonic() - started) * 1000), "data": data}
    if not result["success"]:
        result["error"] = {"code": state, "message": message}
    data["evidence_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result
