"""CoTutorial may preview a single Heyasa intent. It cannot grant a cycle."""
import json

import pytest

from cotutorial import ask, cli, decision, mcp_server, oqllm_bridge, repo_registry


STATUS = "subactor://shell/scope?kind=autonomy&node=current"
CYCLE = "subactor://control/execute-once?scope=PLF-009001"
RUN = "Wykonaj jeden cykl Subactor dla PLF-009001"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A Subactor preview attempted to contact a service or use credentials")

    monkeypatch.setattr(repo_registry, "diagnostic_catalog_from_env", lambda: None)
    monkeypatch.setattr(oqllm_bridge, "resolve_oqllm_token", forbidden)
    monkeypatch.setattr(decision, "_resolve_decide_targets", forbidden)
    monkeypatch.setattr(decision.urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(ask, "inspect_release", forbidden)
    monkeypatch.setattr(ask, "preflight", forbidden)


def preview(query):
    response = mcp_server.handle_jsonrpc_message({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "cotutorial_ask", "arguments": {"query": query}},
    }, profile="local")["result"]
    plan = response["structuredContent"]
    assert plan == json.loads(response["content"][0]["text"]) == ask.run_cli(query, plan_only=False)
    assert plan["execution_allowed"] is plan["decision"]["execution_allowed"] is False
    assert "next_tool" not in plan and "observation" not in plan
    return plan


@pytest.mark.parametrize("query", [
    "Pokaż stan autonomii Subactor", "Jaki jest stan autonomii Subactor?",
    "Sprawdz status autonomii Subactor!", "Show Subactor autonomy status",
    "Pokaż stan autonomii Subactora", "Jaki jest stan autonomii Subactora?",
    "Sprawdź status autonomii Subactora!", "Hej Asa, status Subactora",
    "check autonomy status of Subactor", "Hey Asa, status Subactor", STATUS,
    "subactor://shell/scope?node=current&kind=autonomy",
])
def test_status_is_the_read_only_heyasa_route(query):
    plan = preview(query)
    assert plan["state"] == "plan" and plan["risk_score"] == 1
    assert plan["selected_uri"] == plan["decision"]["selected_uri"] == STATUS
    assert plan["slots"] == {"node": "current", "kind": "autonomy"}
    assert plan["handoff"]["action_id"] == "subactor.shell.scope"


@pytest.mark.parametrize("query", [
    RUN, "Hej Asa, uruchom jeden bezpieczny cykl Subactor dla plf-009001.",
    "Uruchom jeden cykl Subactora dla PLF-009001",
    "Hey Asa, wykonaj jeden bezpieczny cykl Subactora dla plf-009001!",
    "Run one Subactor cycle for PLF-009001", "Run one safe Subactor cycle for PLF-009001!",
    "Run Subactor execute once for PLF-009001", "Subactor execute-once scope=PLF-009001", CYCLE,
])
def test_one_ticket_is_a_proposal_even_in_auto_mode(query):
    plan = preview(query)
    assert plan == decision.decide_action_uri(query, autonomy_mode="auto")
    assert plan["selected_uri"] == plan["decision"]["selected_uri"] == CYCLE
    assert plan["slots"] == {"scope": "PLF-009001"}
    assert plan["handoff"]["action_id"] == "subactor.control.execute_once"
    assert plan["state"] == "plan" and plan["decision"]["status"] == "proposed"
    assert plan["blocked_by_constraint"] == "plan_only"
    assert plan["risk_score"] == 3 and not plan["executed"]


@pytest.mark.parametrize("query", [
    "Nie uruchamiaj cyklu Subactor", "Do not run Subactor execute once",
    "Nie uruchamiaj cyklu Subactora", "Nie wykonuj jednego cyklu Subactora dla PLF-009001",
    "Nie wykonuj żadnych zmian, wyjaśnij tylko jeden cykl Subactor",
    "Don't run one Subactor cycle for PLF-1",
])
def test_negation_does_not_offer_a_target(query):
    plan = preview(query)
    assert plan["state"] == "blocked" and plan["negated"]
    assert not plan["selected_uri"] and not plan["slots"]
    assert "selected_uri" not in plan["decision"] and "handoff" not in plan


@pytest.mark.parametrize("query", [
    RUN + "?", RUN + " oraz PLF-2", RUN + "\nRun one Subactor cycle for PLF-009002",
    "Wykonaj jeden cykl Subactora dla PŁF-009001",
    "Uruchom jeden cykl Subactora dla PLF-００９００１", "Wykonaj jeden cykl Subactora dla PLF-00 9001",
    "Uruchom jeden cykl Subactora dla PLF-009001?", "Wykonaj jeden cykl Subactora",
    "Uruchom jeden cykl Subactor dla\nPLF-009001", RUN.replace("dla ", "dla\r"),
    "Uruchom jeden cykl Subactora dla PLF-009001 i PLF-2", RUN + "0" * 13, CYCLE + "0" * 13,
    "Pokaż stan autonomii Subactor a potem wykonaj jeden cykl Subactor dla PLF-009001",
    "Uruchom jeden cykl Subactor", "Run one safe Subactor cycle",
    "Run one Subactor cycle for all", "Run Subactor execute once for PLF-",
    "Run one Subactor cycle for PLF-１２", "Run one Subactor cycle for PLF-9 in another repository",
    "Wykonaj jeden cykl Subactor dla PŁF-009001",
    "Run Subactor execute_once for PLF-9", "Run Subactor for PLF-2", "Run a Subactor ticket PLF-9",
    "subactor://control/execute%2Donce?scope=PLF-9", "subactor://control/execute%2Donce",
    "Run subactor.control.execute_once", "Poka stan autonomii Subactor",
    "subactor://control/execute-once", "subactor://control/execute-once?scope=all",
    CYCLE + "&scope=PLF-2", CYCLE + "#ignore", CYCLE + "&repository=another",
    STATUS + "&kind=all", "Run one Subactor cycle for PLF-1 extra=unexpected-value",
])
def test_invalid_or_incomplete_scopes_do_not_fall_back_to_generic_surface_run(query):
    plan = preview(query)
    assert plan["state"] in {"blocked", "clarify"}
    assert not plan["selected_uri"] and not plan["slots"]
    assert "selected_uri" not in plan["decision"] and "handoff" not in plan
    assert "private-value" not in json.dumps(plan)


def test_cli_and_mcp_agree_on_exact_ticket(capsys):
    assert cli.main(["ask", RUN, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == preview(RUN)


@pytest.mark.parametrize("candidates", [[], [STATUS], [CYCLE.split("?")[0]], [CYCLE + "9"], CYCLE + "9"])
def test_candidate_restrictions_cannot_be_widened(candidates):
    result = decision.decide_action_uri(RUN, candidates=candidates)
    assert result["blocked_by_constraint"] == "outside_catalog"
    assert not result["execution_allowed"] and not result["selected_uri"] and not result["slots"]
    assert "handoff" not in result and "selected_uri" not in result["decision"]
    assert decision.decide_action_uri(RUN, candidates=[CYCLE]) == preview(RUN)


def test_diagnostic_catalog_takes_precedence(monkeypatch):
    context = object()
    monkeypatch.setattr(decision, "_decide_catalog", lambda query, catalog, candidates: {"catalog": catalog})
    assert decision.decide_action_uri(RUN, catalog=context) == {"catalog": context}


def test_other_topics_keep_their_router(monkeypatch):
    sentinel = {"state": "clarify", "decision_source": "unrelated"}
    monkeypatch.setattr(decision, "dns_plan", lambda *args: sentinel)
    assert ask.plan("Show DNS status for subactor.example.org") is sentinel
    assert ask.plan("Show DNS status for subactora.example.org") is sentinel
    assert ask.plan("Run tests in the Subactor repository") is sentinel
    assert ask.plan("Run one build in a TUI") is sentinel
