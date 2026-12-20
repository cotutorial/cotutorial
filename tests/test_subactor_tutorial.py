"""A decision can describe one Heyasa command without granting a tool call."""

from copy import deepcopy

import pytest

from cotutorial import decision, oqllm_bridge
from cotutorial.models import Tutorial
from cotutorial.nl_plan import recommendation
from cotutorial.urirun_gate import evaluate_urirun_acceptance

CYCLE = "Run one Subactor cycle for PLF-009001"
STATUS = "Pokaż stan autonomii Subactor"
SOURCE = "PLF-910001"
PREFIX = SOURCE + " [willman-observations] "


def _decision(kind):
    data = {"schema": "cotutorial.decision/v1", "decision_source": "local-deterministic",
            "state": "plan", "negated": False, "execution_allowed": False, "executed": False}
    if kind in {"blocked", "clarify"}:
        reason = "subactor_single_intent_required" if kind == "clarify" else "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"
        return dict(data, state=kind, negated=kind == "blocked", blocked_by_constraint=reason,
                    decision=recommendation(status=kind, reason=reason), selected_uri="", slots={})
    if kind == "cycle":
        uri, action = "subactor://control/execute-once?scope=PLF-009001", "subactor.control.execute_once"
        slots, risk = {"scope": "PLF-009001"}, 3
    else:
        uri, action = "subactor://shell/scope?kind=autonomy&node=current", "subactor.shell.scope"
        slots, risk = {"kind": "autonomy", "node": "current"}, 1
    return dict(data, selected_uri=uri, handoff={"engine": "heyasa", "action_id": action},
                decision=recommendation(uri=uri, risk=risk), slots=slots, risk_score=risk)


def _offline(monkeypatch, decide):
    def forbidden(*args, **kwargs):
        pytest.fail("A local preview reached model configuration or an execution template")

    monkeypatch.setattr(decision, "decide_action_uri", decide)
    for name in ("resolve_oqllm_token", "_chat_completion_json", "select_best_template"):
        monkeypatch.setattr(oqllm_bridge, name, forbidden)


def _manual(tutorial, expected):
    assert tutorial.id == expected
    assert tutorial.generator == "subactor-preview"
    assert len(tutorial.steps) == 1
    step = tutorial.steps[0]
    assert step.actor == "human" and step.kind == "manual"
    assert not (step.probe or step.actions or step.bang_commands or step.human_input)
    assert not step.triggers and not step.sensors and not step.bang_links
    checked = evaluate_urirun_acceptance(tutorial)
    assert checked["accepted"] and not checked["flow"]["steps"]
    restored = Tutorial.from_dict(tutorial.to_dict())
    assert restored.compute_plan_hash() == tutorial.compute_plan_hash()


@pytest.mark.parametrize("kind,text,expected", [
    ("status", STATUS, "subactor-status-preview"),
    ("cycle", CYCLE, "subactor-cycle-PLF-009001"),
    ("blocked", "Do not run a Subactor cycle", "subactor-blocked"),
    ("clarify", "Uruchom cykl Subactor", "subactor-clarify"),
])
@pytest.mark.parametrize("use_llm", [True, False])
def test_local_policy_is_preserved_in_generation(monkeypatch, kind, text, expected, use_llm):
    def decide(query, *, use_remote):
        assert query == text and use_remote is False
        return _decision(kind)

    _offline(monkeypatch, decide)
    tutorial = oqllm_bridge.generate_tutorial(text, use_llm=use_llm)
    _manual(tutorial, expected)
    if kind in {"status", "cycle"}:
        assert _decision(kind)["selected_uri"] in tutorial.steps[0].description
    else:
        assert "subactor://" not in tutorial.steps[0].description


@pytest.mark.parametrize("change", [
    {"selected_uri": "subactor://control/execute-once?scope=PLF-9"},
    {"slots": {"scope": "PLF-009001", "all": True}},
    {"slots": {"scope": "PLF-１２"}}, {"risk_score": 1},
    {"execution_allowed": True}, {"executed": True}, {"decision": {}},
    {"handoff": {"engine": "other", "action_id": "subactor.control.execute_once"}},
    {"handoff": {"engine": "heyasa", "action_id": "subactor.shell.scope"}},
])
def test_inconsistent_decision_exposes_no_target(monkeypatch, change):
    _offline(monkeypatch, lambda *a, **kw: {**_decision("cycle"), **change})
    tutorial = oqllm_bridge.generate_tutorial(CYCLE, use_llm=False)
    _manual(tutorial, "subactor-clarify")
    assert "PLF-" not in str(tutorial.to_dict())


@pytest.mark.parametrize("source,prefix,match", [
    (SOURCE, PREFIX, True), (SOURCE, SOURCE + " [human] ", True),
    ("PLF-910002", PREFIX, False), (None, PREFIX, False), ("", PREFIX, False),
    (SOURCE, "PLF-910001 [two words] ", False), (SOURCE, "PLF-910001 [] ", False),
    (SOURCE, "Nie " + PREFIX, False), (SOURCE, SOURCE + " [human]\n", False),
    ("PLF-１２", "PLF-１２ [q] ", False),
])
def test_only_the_corresponding_source_can_unwrap_a_delegated_title(monkeypatch, source, prefix, match):
    calls = []

    def decide(query, *, use_remote):
        assert use_remote is False
        calls.append(query)
        return _decision("cycle" if query == CYCLE else "clarify")

    _offline(monkeypatch, decide)
    tut = oqllm_bridge.generate_tutorial(prefix + CYCLE, use_llm=False, source_ticket_id=source)
    _manual(tut, "subactor-cycle-PLF-009001" if match else "subactor-clarify")
    assert calls == ([prefix + CYCLE, CYCLE] if match else [prefix + CYCLE])
    assert SOURCE not in str(tut.to_dict())


def test_negative_parent_or_additional_context_cannot_be_ignored(monkeypatch):
    queries = []
    def decide(query, *, use_remote):
        queries.append(query)
        return _decision("blocked" if query.startswith(PREFIX) else "cycle")

    _offline(monkeypatch, decide)
    _manual(oqllm_bridge.generate_tutorial(PREFIX + CYCLE, source_ticket_id=SOURCE), "subactor-blocked")
    assert queries == [PREFIX + CYCLE]
    _manual(oqllm_bridge.generate_tutorial(CYCLE, transcript="Do not dispatch"), "subactor-clarify")


@pytest.mark.parametrize("text", [STATUS, CYCLE, "Nie uruchamiaj cyklu Subactor"])
def test_unrecognized_or_negative_request_cannot_become_generic_work(text):
    observed = decision.decide_action_uri(text, use_remote=False)
    if "handoff" not in observed:
        expected = "subactor-blocked" if observed.get("negated") else "subactor-clarify"
    else:
        expected = "subactor-status-preview" if text == STATUS else "subactor-cycle-PLF-009001"
    _manual(oqllm_bridge.generate_tutorial(text, use_llm=False), expected)


def test_only_approved_decisions_use_the_projection(monkeypatch):
    def diagnostic(*args, **kwargs):
        return {**_decision("status"), "decision_source": "diagnostic-catalog"}

    monkeypatch.setattr(decision, "decide_action_uri", diagnostic)
    no_projection = oqllm_bridge.generate_tutorial(STATUS, use_llm=False)
    assert no_projection.generator != "subactor-preview"
    explicit = oqllm_bridge.load_builtin_templates()[0]
    assert oqllm_bridge.generate_tutorial(STATUS, template_id=explicit["id"]).id == explicit["id"]


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("query,expected", [
    ("Run Subactor for PLF-2", "clarify"),
    ("Run a Subactor ticket PLF-9", "clarify"),
    ("Subactor PŁF-009001", "clarify"),
    ("Run subactor.control.execute", "clarify"),
    ("Nie sprawdzaj Subactor dla PLF-3", "blocked"),
    ("Do not change Subactor PLF-2", "blocked"),
    ("Nie uruchamiaj Subactor", "blocked"),
])
def test_short_control_text_never_falls_through_to_a_model(monkeypatch, query, expected, wrapped):
    def forbidden(*args, **kwargs):
        pytest.fail("A short control command reached model or template selection")

    for name in ("_chat_completion_json", "select_best_template"):
        monkeypatch.setattr(oqllm_bridge, name, forbidden)
    placeholder = "placeholder"
    review = oqllm_bridge.generate_tutorial(
        PREFIX + query if wrapped else query, source_ticket_id=SOURCE if wrapped else None,
        use_llm=True, api_key=placeholder,
    )
    _manual(review, "subactor-" + expected)


@pytest.mark.parametrize("query", [
    "Show DNS status for subactor.example.org",
    "Check status for app.subactor.example",
    "Pokaż panel Subactor w Heyasa",
])
@pytest.mark.parametrize("prefix", ["", PREFIX, SOURCE + " [subactor] "])
def test_source_and_domains_are_not_control_commands(query, prefix):
    tutorial = oqllm_bridge.generate_tutorial(
        prefix + query, source_ticket_id=SOURCE if prefix else None, use_llm=False,
    )
    assert tutorial.generator != "subactor-preview"


def test_queue_name_cannot_supply_a_missing_topic():
    tutorial = oqllm_bridge.generate_tutorial(
        SOURCE + " [subactor] Check database status", source_ticket_id=SOURCE, use_llm=False,
    )
    assert tutorial.generator != "subactor-preview"


@pytest.mark.parametrize("detail", [
    "also run a cycle for PLF-2",
    "run a second operation",
])
def test_producer_description_is_never_discarded(monkeypatch, detail):
    seen = []

    def decide(query, **kwargs):
        seen.append(query)
        return _decision("cycle" if query == CYCLE else "clarify")

    _offline(monkeypatch, decide)
    request = CYCLE + ": " + detail
    tutorial = oqllm_bridge.generate_tutorial(PREFIX + request, source_ticket_id=SOURCE)
    assert seen == [PREFIX + request, request]
    _manual(tutorial, "subactor-clarify")


@pytest.mark.parametrize("field,value", [("execution_allowed", 0), ("risk_score", True)])
def test_recommendation_requires_exact_types(monkeypatch, field, value):
    wrong = _decision("status")
    wrong["decision"][field] = value
    _offline(monkeypatch, lambda *a, **k: wrong)
    _manual(oqllm_bridge.generate_tutorial(STATUS, use_llm=False), "subactor-clarify")


def test_mandatory_model_is_not_reported_as_used(monkeypatch):
    _offline(monkeypatch, lambda *a, **kw: _decision("status"))
    placeholder = "placeholder"
    with pytest.raises(oqllm_bridge.OqllmGenerationError):
        oqllm_bridge.generate_tutorial(STATUS, use_llm=True, api_key=placeholder, require_llm=True)


def test_plan_hash_binds_the_exact_scope(monkeypatch):
    original = _decision("cycle")
    next_decision = deepcopy(original)
    next_decision["slots"]["scope"] = "PLF-9"
    for row in (next_decision, next_decision["decision"]):
        row["selected_uri"] = "subactor://control/execute-once?scope=PLF-9"
    _offline(monkeypatch, lambda query, **kw: original if query == CYCLE else next_decision)
    a = oqllm_bridge.generate_tutorial(CYCLE, use_llm=False)
    b = oqllm_bridge.generate_tutorial(CYCLE.replace("009001", "9"), use_llm=False)
    _manual(b, "subactor-cycle-PLF-9")
    assert a.compute_plan_hash() != b.compute_plan_hash()
