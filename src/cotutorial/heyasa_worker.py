"""Read public Sorust worker evidence. A successful health check alone cannot identify a release."""
from __future__ import annotations

from email.utils import format_datetime, parsedate_to_datetime
import http.client
import json
import re

from cotutorial.auth import config_dir


HEADER = "X-Heyasa-Worker-SHA256"
BINARY = "_bin/heyasa2-worker"
ASSETS = {"/login.js": "text/javascript", "/private.css": "text/css"}
DIGEST = re.compile(r"[a-f0-9]{64}")
VERSION = re.compile(r"\b(wersj\w*|aktualizacj\w*|version|upgrade|updated|worker)\b", re.I)


def expected_digest(read_file, host):
    """Only the local operator can select the file. The request supplies no path."""
    try:
        profile = json.loads(read_file(config_dir() / "heyasa2-release.json", 65536))
        if profile["target"] != host:
            return None
        manifest = json.loads(read_file(profile["sorustManifest"], 4096))
        pins = manifest["sha256"]
        if (manifest["schema"] != "heyasa.apk-sorust-release/v1"
                or not isinstance(pins, dict) or set(pins) != {BINARY, "sorust-artifacts.json"}
                or not all(isinstance(v, str) and DIGEST.fullmatch(v) for v in pins.values())):
            return None
        return pins[BINARY]
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None


def _fresh(headers, media):
    controls = headers.get("Cache-Control", "").lower().split(",")
    return (headers.get("Content-Type", "").partition(";")[0].strip().lower() == media
            and "no-store" in {d.strip() for d in controls} and headers.get("Age", "0") == "0")


def _legacy_dates(fetch):
    dates = {}
    for path, media in ASSETS.items():
        try:
            code, _, headers = fetch(path)
            if code != 200 or not _fresh(headers, media):
                continue
            stamp = headers.get("Last-Modified", "")
            parsed = parsedate_to_datetime(stamp)
            if format_datetime(parsed, usegmt=True) == stamp:
                dates[path] = parsed.isoformat()
        except (ValueError, OSError, OverflowError, http.client.HTTPException):
            continue
    return dates


def inspect_worker(host, health, fetch, read_file):
    """Accept only the identifier returned with this validated, uncached health response."""
    if health is None:
        return {"state": "worker_unavailable"}
    body, headers = health
    if not _fresh(headers, "application/json") or json.loads(body).get("status") != "ok":
        return {"state": "worker_invalid"}
    digest = headers.get(HEADER)
    if digest is None:
        return {"state": "worker_unidentified", "public_last_modified": _legacy_dates(fetch)}
    if not DIGEST.fullmatch(digest):
        return {"state": "worker_invalid"}
    expected = expected_digest(read_file, host)
    state = "worker_unpinned"
    if expected is not None:
        state = "worker_verified" if digest == expected else "worker_mismatch"
    return {"state": state, "sha256": digest}


def summary(worker):
    state = worker["state"]
    message = {
        "worker_verified": "Potwierdzono zgodność z pakietem Sorust.",
        "worker_mismatch": "Działa inna wersja niż wskazany pakiet Sorust.",
        "worker_unpinned": "Brak poprawnego manifestu Sorust do porównania.",
        "worker_unavailable": "Nie udało się odczytać wersji serwera.",
        "worker_invalid": "Odpowiedź serwera nie pozwala potwierdzić wersji.",
        "worker_unidentified": "Serwer nie podał identyfikatora wersji. Aktualizacja niepotwierdzona.",
    }[state]
    if "sha256" in worker:
        message += " SHA-256 " + worker["sha256"]
    dates = worker.get("public_last_modified", {})
    if dates:
        message += " Daty plików " + ", ".join(f"{name} {date}" for name, date in dates.items())
    return message
