"""GitEv routing uses an explicit project, one generator and a trusted read-back."""
import io
import json
import sys
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from cotutorial import gitev_route as route, oqllm_probe


class Reply(io.BytesIO):
    def __init__(self, value, status=200, headers=None):
        super().__init__(json.dumps(value).encode())
        self.status = status
        self.headers = headers or {}


class Gateway:
    def __init__(self):
        self.calls = []
        self.projects = []
        self.ids = [route.MODEL]
        self.chat = {
            "provider": "openrouter", "model": route.WIRE_MODEL,
            "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
        }

    def open(self, request, timeout):
        assert request.get_header("Authorization") == "Bearer test-key"
        assert request.full_url.startswith("https://api.oqllm.com/")
        body = json.loads(request.data) if request.data else None
        self.calls.append((request.get_method(), request.full_url, body))
        if request.full_url.endswith("/v1/mesh/?action=projects"):
            if body is not None:
                self.projects.append(dict(body))
                return Reply({"ok": True, "project": body}, 201)
            return Reply({"ok": True, "count": len(self.projects), "projects": self.projects})
        if request.full_url.endswith("/v1/models/"):
            return Reply({"data": [{"id": name} for name in self.ids]})
        assert request.full_url.endswith("/v1/chat/completions")
        assert request.get_header("X-subllm-provider-order") == "openrouter"
        assert body["model"] in self.ids and body["stream"] is False
        return Reply(self.chat)


@pytest.fixture
def gateway(monkeypatch):
    gateway = Gateway()
    monkeypatch.setenv("OQLLM_API_KEY", "test-key")
    monkeypatch.setenv("OQLLM_API", "https://other.invalid")
    monkeypatch.setenv("OQLLM_MODEL", "qwen3.5:4b")
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: gateway)
    return gateway


def invoke(capsys, argv, status=0):
    assert route.main(argv) == status
    text = capsys.readouterr().out
    assert "test-key" not in text and "PRIVATE" not in text
    return json.loads(text)


def test_assignment_is_scoped_verified_and_idempotent(gateway, capsys):
    gateway.projects.append({"project_slug": "other", "llm_model": "other", "name": "PRIVATE"})
    assert invoke(capsys, ["assign"])["state"] == "assigned"
    assert [r[0] for r in gateway.calls] == ["GET", "POST", "GET"]
    project = gateway.projects[1]
    assert project["project_slug"] == "gitev"
    assert project["llm_model"] == "deepseek-v4.1-flash-1214"
    assert project["routing_policy"] == {
        "provider": "openrouter", "wire_model": "deepseek/deepseek-v4.1-flash-1214", "allow_fallback": False,
    }
    assert project["allowed_scopes"] == ["dsl"]
    assert invoke(capsys, ["assign"])["state"] == "assigned"
    assert [r[0] for r in gateway.calls].count("POST") == 1
    assert invoke(capsys, ["check"])["state"] == "ready"


def test_existing_project_is_not_overwritten(gateway, capsys):
    gateway.projects.append({"project_slug": "gitev", "llm_model": "qwen3.5:4b"})
    assert invoke(capsys, ["assign"], 2)["state"] == "binding_conflict"
    assert not any(c[0] == "POST" for c in gateway.calls)


def test_catalog_does_not_substitute_1017(gateway, capsys):
    invoke(capsys, ["assign"])
    gateway.ids = ["deepseek-v4.1-flash-1017", "deepseek-v4.1-flash", route.MODEL + ":latest",
                   route.WIRE_MODEL + ":batch", "other/" + route.MODEL, "PRIVATE"]
    assert oqllm_probe.main(["--gitev", "--json"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "model_not_listed"
    assert "/v1/models/" in result["reason"] and "PRIVATE" not in str(result)
    assert result["chat_sent"] is False and "verified_model" not in result
    assert not any(url == route.CHAT for _, url, _ in gateway.calls)


@pytest.mark.parametrize("change", [
    {"provider": "ollama"}, {"provider": ""}, {"model": "deepseek-v4.1-flash-1017"},
    {"choices": []}, {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]},
    {"choices": [{"message": {"content": "PRIVATE"}, "finish_reason": "length"}]},
    {"error": "PRIVATE"},
])
def test_bad_proof_never_claims_readiness(gateway, capsys, change):
    invoke(capsys, ["assign"])
    gateway.chat.update(change)
    assert invoke(capsys, ["check"], 2)["state"] != "ready"


@pytest.mark.parametrize("ids,expected", [
    ([route.MODEL], route.MODEL), ([route.WIRE_MODEL], route.WIRE_MODEL),
    ([route.WIRE_MODEL, route.MODEL], route.MODEL),
])
def test_run_uses_only_the_pinned_generator_and_checks_each_reply(gateway, capsys, tmp_path, monkeypatch,
                                                                  ids, expected):
    gateway.ids = ids
    invoke(capsys, ["assign"])
    replies = tmp_path / "answers"
    argv = ["run", "--root", str(tmp_path), "--bundle", str(tmp_path), "--pin", "a" * 64,
            "--only", "urn:gitev:slice:one", "--replies", str(replies)]
    def run(root, bundle, pin, dest, *, model, url, only, opener):
        assert (root, bundle, pin, dest) == (tmp_path, tmp_path, "a" * 64, replies)
        assert only == "urn:gitev:slice:one"
        assert url == "https://api.oqllm.com" and model == expected
        with opener.open(urllib.request.Request(url + "/v1/models/"), timeout=10) as resp:
            assert model in [entry["id"] for entry in json.load(resp)["data"]]
        body = {"model": model, "messages": [{"role": "user", "content": "PRIVATE"}], "stream": False}
        req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode())
        with opener.open(req, timeout=30) as resp:
            assert json.load(resp)["model"] == model
        return {"jobs": [{"status": "written", "model": model, "error": "PRIVATE"}]}
    monkeypatch.setitem(sys.modules, "gitev", SimpleNamespace(slm=SimpleNamespace(run=run)))
    result = invoke(capsys, argv)
    assert result["written"] == 1 and result["verified_model"] == expected
    assert [b["model"] for _, url, b in gateway.calls if url == route.CHAT] == [expected, expected]
    gateway.chat["provider"] = "other"
    assert invoke(capsys, argv, 2)["state"] == "provider_mismatch"
    assert sum("PRIVATE" in str(c) for c in gateway.calls) == 1


def test_catalog_change_invalidates_canary_before_job(gateway, capsys):
    invoke(capsys, ["assign"])
    gateway.ids = [route.WIRE_MODEL]
    client = route.GitEvRoute()
    client.check()
    gateway.ids = [route.MODEL]
    with pytest.raises(route.RouteError, match="catalog_changed"):
        client.open(urllib.request.Request(route.MODELS), timeout=1)
    body = {"model": route.WIRE_MODEL, "stream": False, "messages": ["PRIVATE"]}
    with pytest.raises(route.RouteError, match="unexpected_request"):
        client.open(urllib.request.Request(route.CHAT, data=json.dumps(body).encode()), timeout=1)
    assert sum(url == route.CHAT for _, url, _ in gateway.calls) == 1
    assert "PRIVATE" not in str(gateway.calls)


def test_check_never_creates_a_binding(gateway, capsys):
    assert invoke(capsys, ["check"], 2)["state"] == "unassigned"
    assert [r[0] for r in gateway.calls] == ["GET"]


def test_assignment_requires_fresh_readback(gateway, capsys, monkeypatch):
    original = gateway.open
    def open_without_persisting(request, timeout):
        reply = original(request, timeout)
        gateway.projects.clear()
        return reply
    monkeypatch.setattr(gateway, "open", open_without_persisting)
    assert invoke(capsys, ["assign"], 2)["state"] == "assignment_unconfirmed"


@pytest.mark.parametrize("code", [302, 402, 502])
def test_http_errors_are_terminal_and_redacted(gateway, capsys, monkeypatch, code):
    invoke(capsys, ["assign"])
    original = gateway.open
    def reject(request, timeout):
        if request.full_url == route.CHAT:
            raise urllib.error.HTTPError(request.full_url, code, "PRIVATE", {}, io.BytesIO(b"PRIVATE"))
        return original(request, timeout)
    monkeypatch.setattr(gateway, "open", reject)
    assert invoke(capsys, ["check"], 2)["state"] == f"http_{code}"


def test_provider_proof_checked_again_on_job(gateway, capsys, monkeypatch):
    invoke(capsys, ["assign"])
    del gateway.chat["provider"]
    original = gateway.open
    headers = {"X-Subactor-Provider": "openrouter", "X-Subactor-Model": route.WIRE_MODEL}
    def with_headers(request, timeout):
        response = original(request, timeout)
        response.headers = headers
        return response
    monkeypatch.setattr(gateway, "open", with_headers)
    client = route.GitEvRoute()
    client.check()
    headers["X-Subactor-Provider"] = "other"
    gateway.chat["provider"] = "openrouter"
    req = urllib.request.Request(route.CHAT, data=json.dumps({
        "model": route.MODEL, "messages": [], "stream": False,
    }).encode())
    with pytest.raises(route.RouteError, match="provider_mismatch"):
        client.open(req, timeout=1)
    assert client.verified_jobs == 0


def test_opener_rejects_other_routes_and_fallbacks_before_network(gateway):
    client = route.GitEvRoute()
    for url, data in [("https://other.invalid/v1/models/", None),
                      (route.CHAT, {"model": route.MODEL, "stream": False}),
                      (route.CHAT, {"model": route.MODEL, "stream": False, "fallback": "other"}),
                      (route.CHAT, {"model": "qwen3.5:4b", "stream": False})]:
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None)
        with pytest.raises(route.RouteError, match="unexpected_request"):
            client.open(req, timeout=1)
    assert gateway.calls == []


def test_probe_cannot_hide_route_failure(gateway):
    with pytest.raises(SystemExit) as exc:
        oqllm_probe.main(["--gitev", "--report-only"])
    assert exc.value.code == 2
    assert gateway.calls == []
