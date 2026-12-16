"""No inference, browser or registrar effects in the DNS planner."""
import json
from unittest.mock import Mock

import pytest

from cotutorial import nl_plan
from cotutorial.decision import decide_action_uri

QUERY = "Zmień w premium.pl DNS domeny przyklad.pl według Pleska na panel.pl"
URI = nl_plan.CUTOVER + "/przyklad.pl/panel.pl/dns"


@pytest.fixture
def planner(monkeypatch):
    bridge = Mock()
    bridge.cutover_request.return_value = {"domain": "przyklad.pl"}
    bridge.run_cutover.side_effect = lambda request, *, plan_only: {
        "state": request.get("state", "plan"), "selected_uri": URI, "slots": request,
        "negated": request.get("state") == "negated", "risk_score": 3, "execution_allowed": False}
    monkeypatch.setattr(nl_plan, "import_module", lambda _: bridge)
    monkeypatch.setattr("cotutorial.decision._candidate_index", lambda: pytest.fail("unexpected ranking"))
    return bridge


def test_query_uses_planner_only(planner):
    result = decide_action_uri(QUERY)
    planner.run_cutover.assert_called_once_with({"domain": "przyklad.pl"}, plan_only=True)
    assert result["selected_uri"] == URI and not result["execution_allowed"]
    assert result["decision"] == {"schema": nl_plan.VERSION, "selected_uri": nl_plan.CUTOVER,
                                  "risk_score": 3, "execution_allowed": False, "status": "proposed"}


@pytest.mark.parametrize("state", ["negated", "clarify"])
def test_no_executable_selection(planner, state):
    planner.cutover_request.return_value = {"state": state}
    result = decide_action_uri(QUERY)
    assert not result["selected_uri"] and "selected_uri" not in result["decision"]
    assert not result["execution_allowed"]


@pytest.mark.parametrize("allowed", [[], ["proc://cotutorial/watch/tick/v1"]])
def test_candidate_filter_cannot_be_bypassed(planner, allowed):
    result = decide_action_uri(QUERY, candidates=allowed)
    assert result["state"] == "outside_catalog"
    assert not result["selected_uri"] and not result["execution_allowed"]


def test_unavailable_adapter_does_not_fall_through(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError(name=name)
    monkeypatch.setattr(nl_plan, "import_module", missing)
    result = decide_action_uri(QUERY)
    assert result["decision"]["status"] == "unsupported"
    assert "watch/tick" not in json.dumps(result)


def test_generic_denial_is_inert():
    decision = decide_action_uri("Nie wykonuj operacji", use_remote=False)["decision"]
    assert decision["status"] == "blocked" and "selected_uri" not in decision


def test_read_does_not_propose_a_write(planner):
    planner.cutover_request.return_value = {"scope": "inspect"}
    result = decide_action_uri("Sprawdź DNS w premium.pl")
    assert result["decision"]["selected_uri"] == nl_plan.INSPECT
    assert result["decision"]["risk_score"] == 1


@pytest.mark.parametrize("fault", ["down", "denied", "bad_probe", "second_down"])
def test_failed_inference_does_not_blindly_retry(monkeypatch, fault):
    import io
    import urllib.error

    from cotutorial import decision
    monkeypatch.setattr(nl_plan, "_cooldown_until", 0.0)
    monkeypatch.setattr(decision, "_resolve_decide_targets", lambda *args: [
        ("http://first.invalid", None), ("http://second.invalid", None)])
    seen = []
    query = "Pokaż status zadania testowego"

    def infer(req, timeout):
        text = json.loads(req.data)["state"]["query"]
        seen.append(text)
        if len(seen) == 1:
            if fault == "denied":
                raise urllib.error.HTTPError(req.full_url, 403, "denied", {}, None)
            raise TimeoutError
        if text == query:
            if fault == "second_down":
                raise TimeoutError
            choice, vote = "proc://example.invalid/read", True
        else:
            assert timeout <= 8
            _, action, vote = next(row for row in nl_plan._PROBES if row[0] == text)
            choice = "proc://example.invalid/" + action
            if fault == "bad_probe":
                vote = not vote
        data = {"answers": {"action_uri": choice, "risk_score": 2, "execution_allowed": vote}}
        result = io.BytesIO(json.dumps(data).encode())
        result.headers = {}
        return result

    monkeypatch.setattr("urllib.request.urlopen", infer)
    result = decide_action_uri(query, auth_key="unused", candidates=["proc://example.invalid/read"])
    assert seen.count(query) == (2 if fault in {"down", "second_down"} else 1)
    assert result["decision"]["execution_allowed"] is False
    if fault == "down":
        assert result["benchmark"]["eligible"] and result["decision_source"] == "oqllm-decide"
    else:
        assert not result["execution_allowed"]
    if fault == "denied":
        assert seen == [query]


def test_empty_catalog_cannot_enable_unrelated_route():
    result = decide_action_uri("show status", candidates=[], use_remote=False)
    assert not result["execution_allowed"] and not result["selected_uri"]


def test_benchmark_cooldown_and_concurrency(monkeypatch):
    monkeypatch.setattr(nl_plan, "_cooldown_until", 0.0)
    with nl_plan._REFRESH:
        assert nl_plan.benchmark_fallback(None, 1)["reason"] == "busy"
    assert not nl_plan.benchmark_fallback(lambda *_: {}, 1)["eligible"]
    assert nl_plan.benchmark_fallback(None, 1)["reason"] == "cooldown"
