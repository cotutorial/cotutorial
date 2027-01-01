"""A blocker analysis uses a text model and never returns an invented command."""
from __future__ import annotations

import pytest

from cotutorial import oqllm_bridge as bridge
from cotutorial.models import Tutorial, TutorialStep


def _tutorial(actor: str = "machine") -> Tutorial:
    step = TutorialStep(
        id="local-verify", title="Verified", actor=actor, kind="read",
        description="PENDING means that the request waits in the queue.",
        bang_commands=["declared-command"], bang_links=["https://example.invalid/declared"],
    )
    return Tutorial(id="t", title="T", summary="S", steps=[step])


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict] = []
    state = {"answer": {"root_cause": "Queue", "next_actor": "machine", "action_summary": "Wait"}}

    def fake(system, user, **kwargs):
        calls.append({"system": system, "user": user, **kwargs})
        if isinstance(state["answer"], Exception):
            raise state["answer"]
        return state["answer"]

    for name in ("OQLLM_MODEL", "OQLLM_ANALYSIS_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bridge, "_chat_completion_json", fake)
    state["calls"] = calls
    return state


def _analyze(actor: str = "machine", observation: dict | None = None) -> dict:
    return bridge.analyze_blocker(
        _tutorial(actor), "local-verify", observation or {"message": "PENDING"}, api_key="placeholder")


def test_analysis_asks_a_text_model_with_a_bounded_answer(model) -> None:
    result = _analyze()
    call = model["calls"][0]
    assert result["source"] == "oqllm" and result["root_cause"] == "Queue"
    assert call["model"] == bridge.DEFAULT_ANALYSIS_MODEL != "oqlos/system-one-router"
    assert call["token_limit"] == bridge.ANALYSIS_MAX_TOKENS
    assert "PENDING means that the request waits" in call["user"]


def test_configured_model_is_kept(model, monkeypatch) -> None:
    monkeypatch.setenv("OQLLM_MODEL", "chosen")
    _analyze()
    monkeypatch.setenv("OQLLM_ANALYSIS_MODEL", "chosen-for-analysis")
    _analyze()
    assert [c["model"] for c in model["calls"]] == ["chosen", "chosen-for-analysis"]


def test_invented_commands_and_links_are_dropped(model) -> None:
    model["answer"] = {"root_cause": "x", "next_actor": "machine", "extra": "y",
                       "bang_commands": ["gh pr merge 1 --admin"], "bang_links": ["https://example.invalid/other"]}
    result = _analyze()
    assert result["bang_commands"] == ["declared-command"]
    assert result["bang_links"] == ["https://example.invalid/declared"]
    assert "extra" not in result and "--admin" not in str(result)


def test_model_cannot_take_over_a_human_boundary(model) -> None:
    assert _analyze("human")["next_actor"] == "human"
    assert _analyze(observation={"message": "m", "needs_human": True})["next_actor"] == "human"
    model["answer"] = {"root_cause": "x", "next_actor": "anyone"}
    assert _analyze()["next_actor"] == "human"


@pytest.mark.parametrize(("answer", "reason"), [
    ({"action": "route", "status": "unresolved_nl"}, "model_returned_no_root_cause"),
    (bridge.OqllmGenerationError("m", details={"http": 502, "error": "upstream_error"}),
     "model_request_failed:upstream_error"),
    (bridge.OqllmGenerationError("m"), "model_request_failed"),
    (ValueError("private text"), "model_request_failed:ValueError"),
])
def test_fallback_names_its_reason(model, answer, reason) -> None:
    model["answer"] = answer
    result = _analyze()
    assert result["source"] == "deterministic-fallback" and result["fallback_reason"] == reason
    assert result["root_cause"] == "PENDING" and "private text" not in str(result)


@pytest.mark.parametrize(("configured", "limit", "sent"), [(None, 1500, 1500), ("800", 1500, 800), (None, None, 262144)])
def test_token_limit_only_lowers_the_configured_budget(monkeypatch, configured, limit, sent) -> None:
    import json

    seen: list[dict] = []

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self): return json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode()

    def urlopen(request, timeout):
        seen.append(json.loads(request.data))
        return Response()

    if configured is None:
        monkeypatch.delenv("OQLLM_MAX_TOKENS", raising=False)
    else:
        monkeypatch.setenv("OQLLM_MAX_TOKENS", configured)
    monkeypatch.setattr(bridge.urllib.request, "urlopen", urlopen)
    bridge._chat_completion_json("s", "u", api_key="placeholder", token_limit=limit)
    assert seen[0]["max_tokens"] == sent
