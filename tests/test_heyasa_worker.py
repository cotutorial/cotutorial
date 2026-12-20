"""CLI and local stdio MCP worker identity checks. No external traffic or accounts."""
import json
import ssl
from types import SimpleNamespace

import pytest

from cotutorial import ask, cli, heyasa_publish as release, heyasa_worker as worker, mcp_server


SHA = "a" * 64
DATE = "Sun, 20 Dec 2026 09:10:48 GMT"
FRESH = {"Cache-Control": "private, no-store", "Content-Type": "application/json; charset=utf-8"}
HEALTH = json.dumps({"ok": True, "status": "ok", "urn": "urn:heyasa:app:heyasa2", "private": True}).encode()


@pytest.fixture
def site(monkeypatch, tmp_path):
    profile = tmp_path / "heyasa2-release.json"
    manifest = tmp_path / "release.json"
    profile.write_text(json.dumps({"target": release.HOST, "sorustManifest": str(manifest)}))
    manifest.write_text(json.dumps({"schema": "heyasa.apk-sorust-release/v1",
                                    "sha256": {worker.BINARY: SHA, "sorust-artifacts.json": "1" * 64}}))
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(release.socket, "getaddrinfo", lambda *a, **k: [True])
    headers = FRESH | {worker.HEADER: SHA}
    routes = {
        "/": (200, b'Zaloguj przez PersonAuth /login.js id="start"', {}),
        "/api/health": (200, HEALTH, headers),
        "/private/book": (401, b"private-contents", {}),
        **{path: (200, b"unused", {"Content-Type": media, "Cache-Control": "no-store",
                                  "Last-Modified": DATE}) for path, media in worker.ASSETS.items()},
    }
    visited, closed = [], []

    class Site:
        def __init__(self, host, timeout, context):
            assert host == "apk.heyasa.com" and timeout <= 4
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname

        def request(self, method, path, headers):
            assert method == "GET" and path in routes
            assert set(headers) == {"Accept-Encoding", "Connection", "Cache-Control"}
            assert "no-cache" in headers["Cache-Control"]
            visited.append(path)
            self.path = path

        def getresponse(self):
            if isinstance(routes[self.path], Exception):
                raise routes[self.path]
            status, body, metadata = routes[self.path]

            def read(n):
                assert self.path in {"/", "/api/health"} and n <= 65537
                return body[:n]

            return SimpleNamespace(status=status, read=read, getheader=metadata.get)

        def close(self):
            closed.append(self.path)

    monkeypatch.setattr(release.http.client, "HTTPSConnection", Site)
    yield SimpleNamespace(routes=routes, headers=headers, visited=visited, profile=profile, manifest=manifest)
    assert closed == visited


def local_status():
    response = mcp_server.handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call",
         "params": {"name": "cotutorial_heyasa_status", "arguments": {}}}, profile="local")
    return response["result"]["structuredContent"]


def test_same_health_and_digest_for_cli_and_local_mcp(site, capsys):
    assert cli.main(["ask", "Sprawdź wersję Heyasa2"]) == 0
    assert SHA in capsys.readouterr().out
    report = local_status()
    assert report["data"]["worker"] == {"state": "worker_verified", "sha256": SHA}
    assert report["data"]["authenticated_session"] == "not_tested"
    assert site.visited == ["/", "/api/health", "/private/book"] * 2
    assert "private-contents" not in json.dumps(report)
    assert str(site.manifest) not in json.dumps(report)


def test_legacy_dates_never_confirm_an_update(site, capsys):
    del site.headers[worker.HEADER]
    assert cli.main(["ask", "Sprawdź aktualizację Heyasa²"]) == 2
    text = capsys.readouterr().out
    assert "Aktualizacja niepotwierdzona" in text and "2026-12-20T09:10:48+00:00" in text
    report = local_status()
    assert report["success"] and report["data"]["state"] == "public_checks_passed"
    assert report["data"]["worker"] == {
        "state": "worker_unidentified",
        "public_last_modified": {name: "2026-12-20T09:10:48+00:00" for name in worker.ASSETS},
    }
    assert cli.main(["ask", "sprawdź publikację heyasa2", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "public_checks_passed"


def test_invalid_legacy_date_and_transport_error_are_diagnostic_only(site):
    del site.headers[worker.HEADER]
    site.routes["/login.js"] = TimeoutError("private-value")
    site.routes["/private.css"][2]["Last-Modified"] = "private-value"
    report = local_status()
    assert report["data"]["worker"]["public_last_modified"] == {}
    assert "private-value" not in json.dumps(report)


@pytest.mark.parametrize(("change", "state"), [
    ({worker.HEADER: "0" * 64}, "worker_mismatch"),
    ({worker.HEADER: SHA + ", " + SHA}, "worker_invalid"),
    ({worker.HEADER: "private-value"}, "worker_invalid"),
    ({"Age": "100"}, "worker_invalid"),
    ({"Content-Type": "text/html"}, "worker_invalid"),
    ({"Cache-Control": "public, max-age=100"}, "worker_invalid"),
])
def test_never_accept_unidentified_or_cached_replies(site, capsys, change, state):
    site.headers.update(change)
    assert cli.main(["ask", "Check Heyasa2 version", "--json"]) == 2
    raw = capsys.readouterr().out
    report = json.loads(raw)
    assert report["state"] == state and not report["observation"]["success"]
    assert not report["execution_allowed"] and "private-value" not in raw
    assert report["observation"]["data"]["checks"]["health"] == "passed"


@pytest.mark.parametrize("reason", ["absent", "wrong_host", "invalid_pin", "symlink", "relative", "too_big"])
def test_manifest_is_local_and_bounded(site, reason):
    if reason == "absent":
        site.profile.unlink()
    if reason == "wrong_host":
        site.profile.write_text(json.dumps({"target": "other.invalid", "sorustManifest": str(site.manifest)}))
    if reason == "invalid_pin":
        site.manifest.write_text(site.manifest.read_text().replace(SHA, "private-value"))
    if reason == "symlink":
        path = site.manifest.rename(site.manifest.with_suffix(".original"))
        site.manifest.symlink_to(path)
    if reason == "relative":
        site.profile.write_text(json.dumps({"target": release.HOST, "sorustManifest": "release.json"}))
    if reason == "too_big":
        site.manifest.write_text(site.manifest.read_text() + " " * 4097)
    report = ask.run_cli("Check Heyasa2 version", plan_only=False)
    assert report["state"] == "worker_unpinned"
    assert str(site.manifest) not in json.dumps(report)


def test_remote_calls_and_plans_never_touch_the_operator_profile(site, monkeypatch):
    monkeypatch.setattr(release, "_read_file", lambda *a: pytest.fail("profile read"))
    for query in ("Sprawdź wersję Heyasa²", "Check Heyasa2 version"):
        assert ask.run_cli(query, plan_only=True)["state"] == "plan"
    assert ask.run_cli("Update Heyasa2", plan_only=False)["state"] == "blocked"
    assert not site.visited
    assert "worker" not in release.inspect_release(protocol="a2a")["data"]


def test_health_failure_wins_over_a_matching_digest(site):
    site.routes["/api/health"] = (302, HEALTH, site.headers)
    report = ask.run_cli("Check Heyasa2 version", plan_only=False)
    assert report["state"] == "activation_pending"
    assert report["observation"]["data"]["worker"] == {"state": "worker_unavailable"}
    assert site.visited == ["/", "/api/health", "/private/book"]
