"""Tests for Etap 3: Rust Levenshtein/negation/slot kernel, System One /v1/decide, Policy-DSL gates, and constrained OQLLM generation."""

from __future__ import annotations

import json
import urllib.error
from io import BytesIO
from unittest.mock import patch

import pytest

from cotutorial import cli, detect_negation, extract_slots, match_intent
from cotutorial.decision import decide_action_uri, enforce_secret_boundaries
from cotutorial.models import Tutorial
from cotutorial.oqllm_bridge import (
    _chat_completion_json,
    delegated_chat_completion,
    generate_tutorial,
)


def test_rust_levenshtein_negation_and_slot_extraction() -> None:
    catalog = [
        "github-app-install-lockerless zainstaluji aplikacje github willman lockerless",
        "plesk-domain-dns-tls konfiguracja dns plesk ssl",
    ]
    idx, score = match_intent("zainstlauj aplikacje githbu wilman", catalog)
    assert idx == 0 and score >= 0.6

    assert detect_negation("nie uruchamiaj teraz tego scenariusza") is True
    assert detect_negation("please don't execute on prod") is True
    assert detect_negation("nie wolno usuwac sekretow w lockerless") is True
    assert detect_negation("anuluj wdrozenie") is True
    assert detect_negation("clone chrome browser into dev-onboarding") is False
    assert detect_negation("willmos nie ma sudo, zainstaluj oqllm jako root") is False
    assert detect_negation("the host has no sudo, list secrets in lockerless") is False
    assert detect_negation("dzialania wymagajace uprawnien root bez dostepu ssh") is False

    from cotutorial import _detect_negation_fallback
    for q in (
        "nie uruchamiaj teraz tego scenariusza",
        "please don't execute on prod",
        "nie wolno usuwac sekretow w lockerless",
        "willmos nie ma sudo, zainstaluj oqllm jako root",
        "the host has no sudo, list secrets in lockerless",
    ):
        assert _detect_negation_fallback(q) is detect_negation(q), q

    sample_secret = "ghp_" + "1234567890abcdefghij"
    slots = extract_slots(f"klonuj chrome https://github.com/heyasa/willman/settings --vm dev-onboarding api_key {sample_secret}")
    assert slots["browser"] == "chrome"
    assert slots["origin"] == "https://github.com"
    assert slots["org"] == "heyasa"
    assert slots["repo"] == "willman"
    assert slots["vm"] == "dev-onboarding"
    assert slots["field"] == "api_key"
    assert sample_secret not in json.dumps(slots)


@pytest.mark.parametrize(("query", "negated"), [
    ("Do not list tutorial runs", True), ("Please do not list tutorial runs", True), ("Don't list templates", True),
    ("never read the vault", True), ("Nie listuj szablonów", True), ("Proszę nie sprawdzaj teraz statusu", True),
    ("list templates", False), ("the host has no sudo, list secrets in lockerless", False),
    ("I don't read Polish, show the guide", False), ("The app could not read the file", False),
    ("nie mam dostępu, sprawdź status", False),
])
def test_a_direct_prohibition_of_a_read_is_a_negation(query, negated) -> None:
    from cotutorial import _detect_negation_fallback
    from cotutorial.ask import plan

    assert detect_negation(query) is _detect_negation_fallback(query) is negated
    if negated:
        assert plan(query)["selected_uri"] == ""


def test_system_one_decide_offline_remote_and_policy_gates() -> None:
    # Offline deterministic probability distribution & negation Policy-DSL gate
    neg = decide_action_uri("nie usuwaj i nie wykonuj operacji", use_remote=False)
    assert neg["decision_source"] == "local-deterministic"
    assert neg["negated"] is True
    assert neg["execution_allowed"] is False
    assert neg["blocked_by_constraint"] == "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"
    uri_probs = neg["probabilities"]["action_uri"]
    assert abs(sum(uri_probs.values()) - 1.0) < 0.02

    # Remote /v1/decide mocked with receipt + confirm gate on risk_score=3
    class _FakeResp:
        def __init__(self, body: dict, receipt: str) -> None:
            self._raw = json.dumps(body).encode("utf-8")
            self.headers = {"X-OQLLM-Receipt-Id": receipt}

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    remote_body = {
        "answers": {
            "action_uri": "proc://lockerless/leases/issue",
            "risk_score": "3",
            "execution_allowed": True,
        },
        "probabilities": {"action_uri": {"proc://lockerless/leases/issue": 0.94}},
    }
    with patch("urllib.request.urlopen", return_value=_FakeResp(remote_body, "oqdec_test_01")):
        gated = decide_action_uri(
            "issue openrouter lease",
            autonomy_mode="confirm",
            base_url="http://127.0.0.1:11437",
            auth_key="dummy-key",
            use_remote=True,
        )
    assert gated["decision_source"] == "oqllm-decide"
    assert gated["decide_receipt_id"] == "oqdec_test_01"
    assert gated["selected_uri"] == "proc://lockerless/leases/issue"
    assert gated["decision"]["status"] == "blocked"
    assert gated["execution_allowed"] is gated["decision"]["execution_allowed"] is False
    assert gated["blocked_by_constraint"] == "POLICY-AUTONOMY-CONFIRM-GATE"

    # Even a positive vote in auto mode can only propose the route.
    with patch("urllib.request.urlopen", return_value=_FakeResp(remote_body, "oqdec_test_02")):
        proposed = decide_action_uri(
            "issue openrouter lease",
            autonomy_mode="auto",
            base_url="http://127.0.0.1:11437",
            auth_key="dummy-key",
        )
    assert proposed["decision_source"] == "oqllm-decide"
    assert proposed["decision"]["status"] == "proposed"
    assert proposed["selected_uri"] == proposed["decision"]["selected_uri"] == gated["selected_uri"]
    assert proposed["blocked_by_constraint"] is None
    assert proposed["execution_allowed"] is proposed["decision"]["execution_allowed"] is False


def test_enforce_secret_boundaries_promotes_machine_secret_steps() -> None:
    tut = Tutorial.from_dict({
        "id": "unsafe-llm-plan",
        "title": "Unsafe LLM Plan",
        "summary": "Needs secret boundary enforcement",
        "steps": [
            {
                "id": "step-1-put",
                "title": "Store key",
                "actor": "machine",
                "kind": "write",
                "description": "Store secret in Lockerless",
                "actions": [{"uri": "proc://lockerless/secrets/put", "payload": {"name": "x"}}],
            },
            {
                "id": "step-2-2fa",
                "title": "Verify phone 2fa",
                "actor": "machine",
                "kind": "read",
                "description": "Enter otp from phone",
            },
        ],
    })
    cleaned, adjustments = enforce_secret_boundaries(tut)
    assert len(adjustments) == 2
    assert cleaned.steps[0].actor == "human"
    assert cleaned.steps[0].kind == "manual"
    assert cleaned.steps[0].actions == []
    assert cleaned.steps[0].bang_commands
    assert cleaned.steps[1].actor == "human"


def test_oqllm_schema_fallback_headers_and_delegated_chat() -> None:
    seen_reqs: list[tuple[str, dict, dict]] = []

    class _FakeResp:
        def __init__(self, body: dict) -> None:
            self._raw = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    tutorial_json = {
        "id": "llm-gen-1",
        "title": "LLM Gen",
        "summary": "Generated via schema",
        "steps": [
            {
                "id": "step-1",
                "title": "Read targets",
                "actor": "machine",
                "kind": "read",
                "description": "Inspect targets",
                "actions": [{"uri": "vm://twinerd/default/status", "payload": {}}],
            }
        ],
    }

    def _mock_urlopen(req, timeout=30):
        body = json.loads(req.data.decode("utf-8"))
        seen_reqs.append((req.full_url, dict(req.header_items()), body))
        if len(seen_reqs) == 1:
            raise urllib.error.HTTPError(req.full_url, 400, "unsupported schema", None, BytesIO(b"{}"))
        if req.full_url.endswith("/v1/delegated/chat"):
            return _FakeResp({"id": "del_1", "call_id": "call_1", "content": "ok"})
        return _FakeResp({"choices": [{"message": {"content": json.dumps(tutorial_json)}}]})

    with patch("urllib.request.urlopen", side_effect=_mock_urlopen):
        res = _chat_completion_json("sys", "usr", base_url="http://127.0.0.1:11437", json_schema={"type": "object"})
        assert res["id"] == "llm-gen-1"
        assert seen_reqs[0][2]["response_format"]["type"] == "json_schema"
        assert seen_reqs[1][2]["response_format"]["type"] == "json_object"
        assert seen_reqs[0][1].get("Http-referer") == "https://cotutorial.com"
        assert seen_reqs[0][1].get("X-openrouter-title") == "cotutorial"

        sample_secret = "oqllm_live_" + "1234567890abcdef"
        d_res = delegated_chat_completion(f"hello {sample_secret}", permit="pmt_abc", base_url="http://127.0.0.1:11437")
        assert d_res["call_id"] == "call_1"
        assert sample_secret not in json.dumps(seen_reqs[-1][2])


def test_offline_decide_proposes_without_granting_execution(capsys, monkeypatch) -> None:
    monkeypatch.delenv("COTUTORIAL_REPO_REGISTRY", raising=False)
    with patch("urllib.request.urlopen") as request:
        rc = cli.main(["decide", "pokaż stan CoTutorial", "--offline", "--json"])
    request.assert_not_called()
    result = json.loads(capsys.readouterr().out)
    assert result["decision_source"] == "local-deterministic"
    assert result["decision"]["status"] == "proposed"
    assert result["selected_uri"] == result["decision"]["selected_uri"] == "proc://cotutorial/health/query"
    assert result["execution_allowed"] is result["decision"]["execution_allowed"] is False
    assert result["blocked_by_constraint"] is None
    assert rc == 2


@pytest.mark.parametrize("query", [
    "Pokaż dane o skuteczności Twin Owner.",
    "Show performance data for Twin Owner",
    "List project owners",
    "Show the field names",
    "Display the latest build origin",
    "Przegląd zgód dla oceny Atlasu",
    "Review approval for Atlas G18",
    "Sprawdź F3 i zgodność wersji polecenia cotutorial z instalacją usług.",
    "Sprawdź obciążenie i dostępne zasoby hosta przed testami CoTutorial.",
    "Sprawdź zgodność lokalnej paczki CoTutorial z manifestem DockURI.",
])
@pytest.mark.parametrize("mode", ["suggest", "confirm", "auto"])
def test_offline_route_requires_an_operation_subject(query, mode, monkeypatch):
    monkeypatch.delenv("COTUTORIAL_REPO_REGISTRY", raising=False)
    with patch("urllib.request.urlopen") as request:
        result = decide_action_uri(query, autonomy_mode=mode, use_remote=False)
    request.assert_not_called()
    assert result["decision"]["status"] == "clarify"
    assert result["blocked_by_constraint"] == "no_match"
    assert result["selected_uri"] == ""
    assert "selected_uri" not in result["decision"]
    assert result["probabilities"]["action_uri"] == {}
    assert result["execution_allowed"] is result["decision"]["execution_allowed"] is False


_PROJECT_CONTRACT = {"operations": [
    {"id": "project.member.remove", "uri": "proc://lockerless/projects/members/remove", "mutates": True,
     "summary": "Take someone off a project", "nl": {"en": ["^remove (?<email>.+) from project (?<slug>.+)$"]}},
    {"id": "project.member.list", "uri": "proc://lockerless/projects/members/list", "mutates": False,
     "summary": "Members of a project", "nl": {"en": ["^list project members$"]}},
]}


@pytest.mark.parametrize("operations", [_PROJECT_CONTRACT["operations"], _PROJECT_CONTRACT["operations"][:1]])
@pytest.mark.parametrize("query", ["List project members", "Please show project owners", "Pokaż project members"])
def test_read_request_never_proposes_a_mutating_operation(query, operations, monkeypatch):
    # The Lockerless contract comes from another repository and can grow at any time.
    monkeypatch.setattr("cotutorial.decision.load_lockerless_contract", lambda: {"operations": operations})
    selected = decide_action_uri(query, autonomy_mode="auto", use_remote=False)["selected_uri"]
    assert selected == ("proc://lockerless/projects/members/list" if len(operations) == 2 else "")


def test_mutating_request_still_reaches_its_operation(monkeypatch):
    monkeypatch.setattr("cotutorial.decision.load_lockerless_contract", lambda: _PROJECT_CONTRACT)
    result = decide_action_uri("remove jan from project atlas", autonomy_mode="auto", use_remote=False)
    assert result["selected_uri"] == "proc://lockerless/projects/members/remove"
    assert result["execution_allowed"] is False


def test_candidate_restriction_does_not_make_an_incidental_word_a_match(monkeypatch):
    monkeypatch.delenv("COTUTORIAL_REPO_REGISTRY", raising=False)
    result = decide_action_uri(
        "Show Twin Owner outcomes", candidates=["proc://lockerless/secrets/reveal"], use_remote=False,
    )
    assert result["decision"]["status"] == "clarify"
    assert result["selected_uri"] == ""
    assert result["execution_allowed"] is result["decision"]["execution_allowed"] is False


@pytest.mark.parametrize(("query", "uri"), [
    ("Show CoTutorial status", "proc://cotutorial/health/query"),
    ("list templates", "proc://cotutorial/templates/list"),
    ("pokaż szablony CoTutorial", "proc://cotutorial/templates/list"),
    ("sklonuj przeglądarkę", "proc://cotutorial/twinerd/clone-plan/v1"),
    ("list lockerless approvals", "proc://lockerless/approvals/list"),
    ("list secrets", "proc://lockerless/secrets/list"),
    ("wydaj lease openrouter", "proc://lockerless/leases/issue"),
])
def test_named_operation_still_has_a_preview(query, uri, monkeypatch):
    monkeypatch.delenv("COTUTORIAL_REPO_REGISTRY", raising=False)
    result = decide_action_uri(query, use_remote=False)
    assert result["selected_uri"] == uri
    assert result["execution_allowed"] is result["decision"]["execution_allowed"] is False


def test_cli_decide_and_enriched_ask(capsys) -> None:
    rc_blocked = cli.main(["decide", "nie uruchamiaj wdrozenia", "--offline", "--json"])
    assert rc_blocked == 2
    dec_out = json.loads(capsys.readouterr().out)
    assert dec_out["decision"]["status"] == "blocked"
    assert dec_out["execution_allowed"] is dec_out["decision"]["execution_allowed"] is False
    assert dec_out["blocked_by_constraint"] == "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"

    rc_ask = cli.main(["ask", "klonuj przegladarke chrome --vm dev-onboarding", "--json"])
    assert rc_ask == 0
    ask_out = json.loads(capsys.readouterr().out)
    assert ask_out["slots"]["browser"] == "chrome"
    assert ask_out["slots"]["vm"] == "dev-onboarding"
    assert "selected_uri" in ask_out

    # Ensure generate_tutorial falls back cleanly offline and preserves pre-routed structure
    fallback = generate_tutorial("clone browser chrome --vm dev-onboarding", use_llm=False)
    assert fallback.steps


def test_system_one_lockerless_ranking_and_noul_options_payload() -> None:
    show_lk = decide_action_uri("pokaz wpisy w lockerless", use_remote=False)
    assert show_lk["selected_uri"] == "proc://lockerless/secrets/list"
    assert show_lk["decision"]["status"] == "proposed"
    assert show_lk["execution_allowed"] is show_lk["decision"]["execution_allowed"] is False

    neg_lk = decide_action_uri("nie usuwaj sekretow w lockerless", use_remote=False)
    assert neg_lk["selected_uri"].startswith("proc://lockerless/secrets/")
    assert neg_lk["execution_allowed"] is False
    assert neg_lk["blocked_by_constraint"] == "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"

    lease_lk = decide_action_uri("wydaj lease openrouter", use_remote=False)
    assert lease_lk["selected_uri"] == "proc://lockerless/leases/issue"

    clone_vm = decide_action_uri("sklonuj chrome do --vm dev-onboarding", use_remote=False)
    assert clone_vm["selected_uri"] == "proc://cotutorial/twinerd/clone-plan/v1"
    assert clone_vm["slots"]["vm"] == "dev-onboarding"
    assert clone_vm["slots"]["browser"] == "chrome"

    captured: list[dict] = []

    class _FakeResp:
        def __init__(self, body: dict) -> None:
            self._raw = json.dumps(body).encode("utf-8")
            self.headers = {"X-OQLLM-Receipt-Id": "oqdec_noul_opts"}

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def _capture(req, timeout=10):
        captured.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp({
            "answers": {
                "action_uri": "proc://lockerless/secrets/list",
                "risk_score": "1",
                "execution_allowed": "false",
            },
            "probabilities": {},
        })

    with patch("urllib.request.urlopen", side_effect=_capture):
        out = decide_action_uri("pokaz wpisy w lockerless", base_url="http://127.0.0.1:11437", auth_key="tok", use_remote=True)

    q_by_id = {q["id"]: q for q in captured[0]["questions"]}
    assert q_by_id["execution_allowed"]["options"] == ["true", "false"]
    assert captured[0]["timeout"] >= 15
    assert captured[0]["keep_alive"] == 300
    assert out["selected_uri"] == "proc://lockerless/secrets/list"
    assert out["execution_allowed"] is False
    assert out["blocked_by_constraint"] == "POLICY-NOUL-NEGATION-BLOCKS-EXECUTION"

    from cotutorial.contracts import CONTRACT_VERSION
    assert CONTRACT_VERSION == "0.9.0"


def test_decide_action_uri_local_oqllm_sub03_headers_float_risk_and_fallback() -> None:
    from unittest.mock import patch

    seen: list[tuple[str, dict, dict]] = []

    class _FakeResp:
        def __init__(self, body: dict, receipt_id: str) -> None:
            self._raw = json.dumps(body).encode("utf-8")
            self.headers = {"X-OQLLM-Receipt-Id": receipt_id}

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def _capture(req, timeout=30):
        body = json.loads(req.data.decode("utf-8"))
        hdrs = {k.lower(): v for k, v in req.header_items()}
        seen.append((req.full_url, body, hdrs))
        return _FakeResp(
            {
                "model": "d1:3b",
                "decision_source": "native_d1",
                "answers": {
                    "action_uri": "proc://lockerless/secrets/list",
                    "risk_score": 2.65,
                    "execution_allowed": True,
                },
                "probabilities": {},
            },
            "oqdec_native_d1_01",
        )

    with patch("cotutorial.decision._is_loopback_port_open", return_value=True), patch(
        "urllib.request.urlopen", side_effect=_capture
    ):
        out = decide_action_uri("pokaz wpisy w lockerless", autonomy_mode="confirm", auth_key="k", use_remote=True)

    assert len(seen) == 1
    url, payload, hdrs = seen[0]
    assert url == "http://127.0.0.1:11437/v1/decide"
    assert payload["timeout"] == 30 and payload["keep_alive"] == 300
    assert hdrs.get("x-subactor-application") == "cotutorial"
    assert hdrs.get("x-subactor-function") == "decide"
    assert out["decision_source"] == "oqllm-decide"
    assert out["decision_model"] == "d1:3b"
    assert out["remote_decision_source"] == "native_d1"
    assert out["decide_receipt_id"] == "oqdec_native_d1_01"
    assert out["risk_score"] == 3
    assert out["execution_allowed"] is False
    assert out["blocked_by_constraint"] == "POLICY-AUTONOMY-CONFIRM-GATE"

    with patch("cotutorial.decision._is_loopback_port_open", return_value=False):
        fb = decide_action_uri("pokaz wpisy w lockerless", auth_key="", use_remote=True)
    assert fb["decision_source"] == "local-deterministic"
    assert fb["selected_uri"] == "proc://lockerless/secrets/list"
    assert fb["decision"]["status"] == "proposed"
    assert fb["execution_allowed"] is fb["decision"]["execution_allowed"] is False
    assert fb["decision_model"] is None


def test_decide_action_uri_classifies_timeout_and_504_explicitly() -> None:
    import io
    import urllib.error
    from unittest.mock import patch

    http_504 = urllib.error.HTTPError(
        "http://127.0.0.1:11437/v1/decide", 504, "Gateway Timeout", hdrs=None, fp=io.BytesIO(b"{}")
    )
    for err, expected in [
        (TimeoutError("timed out"), "timeout"),
        (urllib.error.URLError(TimeoutError("timed out")), "timeout"),
        (http_504, "timeout"),
        (ValueError("bad json"), "inference_error"),
    ]:
        with patch("urllib.request.urlopen", side_effect=err):
            out = decide_action_uri(
                "sprawdz status dockuri",
                candidates=["proc://cotutorial/watch/tick/v1"],
                base_url="http://127.0.0.1:11437",
                auth_key="",
                use_remote=True,
                timeout=15.0,
            )
        assert out["blocked_by_constraint"] == expected
        assert out["decision"]["reason"] == expected
        assert out["decision"]["status"] == "blocked"
        assert out["execution_allowed"] is False


def test_decide_action_uri_preranks_unfiltered_remote_candidates_to_top_8() -> None:
    from unittest.mock import patch

    captured: list[list[str]] = []

    class _FakeResp:
        headers = {}

        def read(self) -> bytes:
            return json.dumps({
                "model": "d1:2b",
                "decision_source": "native_d1",
                "answers": {
                    "action_uri": "proc://lockerless/secrets/list",
                    "risk_score": 1.0,
                    "execution_allowed": True,
                },
                "probabilities": {},
            }).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def _capture(req, timeout=30):
        body = json.loads(req.data.decode("utf-8"))
        q = next(item for item in body["questions"] if item["id"] == "action_uri")
        captured.append(q["options"])
        return _FakeResp()

    with patch("cotutorial.decision._is_loopback_port_open", return_value=True), patch(
        "urllib.request.urlopen", side_effect=_capture
    ):
        out = decide_action_uri("pokaz wpisy w lockerless", auth_key="", use_remote=True)

    assert len(captured) == 1
    assert 1 <= len(captured[0]) <= 8
    assert "proc://lockerless/secrets/list" in captured[0]
    assert out["selected_uri"] == "proc://lockerless/secrets/list"
    assert out["execution_allowed"] is False

    # Unmatched query with candidates=None skips doomed 63-URI remote call.
    with patch("cotutorial.decision._is_loopback_port_open", return_value=True), patch(
        "urllib.request.urlopen", side_effect=AssertionError("unexpected remote call")
    ):
        unmatched = decide_action_uri("show zephyrglimmer", auth_key="", use_remote=True)
    assert unmatched["decision"]["status"] == "clarify"
    assert unmatched["blocked_by_constraint"] == "no_match"
    assert unmatched["execution_allowed"] is False


