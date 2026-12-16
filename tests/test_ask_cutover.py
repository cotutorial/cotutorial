"""Offline acceptance checks for the premium.pl one-sentence CLI."""

import base64
import hashlib
import hmac
import json
import sys
import time
from contextlib import nullcontext
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from cotutorial import auth, cli
from cotutorial import curllm_bridge as bridge

PROMPT = (
    "Zmień w premium.pl delegację DNS domeny przyklad.pl zgodnie ze strefą Pleska na panel.pl, "
    "a po potwierdzeniu delegacji wystaw i sprawdź certyfikat TLS dla domeny i www."
)
IP = "93.184.216.34"


@pytest.fixture
def dns_errors(monkeypatch):
    """Provide just the exception types for simulated delegation, never a resolver."""
    try:
        import dns.exception
    except ModuleNotFoundError as exc:
        if exc.name != "dns":
            raise

        class DNSException(Exception):
            pass

        class Timeout(DNSException):
            pass

        dns = ModuleType("dns")
        dns.exception = ModuleType("dns.exception")
        dns.exception.DNSException = DNSException
        dns.exception.Timeout = Timeout
        monkeypatch.setitem(sys.modules, "dns", dns)
        monkeypatch.setitem(sys.modules, "dns.exception", dns.exception)
    return dns.exception


@pytest.fixture
def profile(tmp_path, monkeypatch):
    cfg = {
        "panel": "panel.pl",
        "address": IP,
        "vm": "default",
        "entry": "demo",
        "adapter": "unused",
    }
    (tmp_path / "dns-cutover.json").write_text(json.dumps(cfg))
    monkeypatch.setenv("COTUTORIAL_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("COTUTORIAL_DNS_GRANT", raising=False)
    monkeypatch.setattr(
        bridge, "_cutover_adapter", lambda _: pytest.fail("unexpected adapter")
    )
    monkeypatch.setattr(
        auth, "lease_tellmesh_grant_hmac", lambda: pytest.fail("unexpected lease")
    )
    return cfg


@pytest.mark.parametrize(
    ("text", "wanted"),
    [
        (PROMPT, "dns-www-tls"),
        (
            "Zaloguj się do premium.pl, zmień DNS domeny przyklad.pl zgodnie z konfiguracją Pleska na panel.pl, wystaw TLS i sprawdź działanie strony.",
            "dns-www-tls",
        ),
        (
            "zaloguj sie premium.pl i zmien dns dla domeny przyklad.pl zgodnie z ustawieniami na plesk panel.pl",
            "dns",
        ),
        (
            "Change DNS for przyklad.pl at premium.pl to Plesk on panel.pl and issue TLS",
            "dns-www-tls",
        ),
        (
            "Sprawdź w premium.pl DNS i TLS domeny przyklad.pl na Plesku panel.pl",
            "inspect",
        ),
    ],
)
def test_local_plan(profile, capsys, text, wanted):
    for cmd in (["ask", text, "--plan"], ["decide", text]):
        assert cli.main([*cmd, "--json"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert (
            data["selected_uri"]
            == f"proc://cotutorial/dns/cutover/v1/przyklad.pl/panel.pl/{wanted}/{IP}"
        )
        assert not data["execution_allowed"]
        assert data["slots"]["ns"] == ["ns1.przyklad.pl", "ns2.przyklad.pl"]


@pytest.mark.parametrize(
    "text",
    [
        "Nie " + PROMPT,
        PROMPT + "?",
        PROMPT + " i usuń strefę",
        PROMPT.replace("przyklad.pl", "przyklad.pl i inna.pl"),
        PROMPT.replace("przyklad.pl", "panel.pl"),
        PROMPT.replace("przyklad.pl", "x.przyklad.pl"),
        PROMPT + " bez TLS",
    ],
)
def test_ambiguous_never_runs(profile, capsys, text):
    cli.main(["ask", text, "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["state"] in {"negated", "clarify"}
    assert not data["execution_allowed"]


def signed(uri, **changes):
    def enc(raw):
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    payload = {
        "schema": "tellmesh.grant-receipt/v1",
        "principal": "cotutorial-cli",
        "approved_by": "owner",
        "expires_at": int(time.time()) + 600,
        "effects": ["exec"],
        "uri": uri,
        **changes,
    }
    body = enc(json.dumps(payload).encode())
    return f"tmrcpt1.{body}." + enc(
        hmac.digest(b"test-key", body.encode(), hashlib.sha256)
    )


@pytest.mark.parametrize(
    "changes",
    [
        None,
        {"uri_pattern": "*"},
        {"expires_at": 1},
        {"expires_at": None},
        {"principal": "other"},
        {"effects": ["read"]},
        {"approved_by": "cotutorial-cli"},
        {"uri_pattern": "proc://cotutorial/dns/cutover/v1/other.pl"},
    ],
)
def test_no_implicit_authority(profile, capsys, changes, monkeypatch):
    if changes:
        uri = bridge.run_cutover(bridge.cutover_request(PROMPT), plan_only=True)[
            "selected_uri"
        ]
        monkeypatch.setenv("COTUTORIAL_DNS_GRANT", signed(uri, **changes))
        monkeypatch.setattr(auth, "lease_tellmesh_grant_hmac", lambda: "test-key")
    assert cli.main(["ask", PROMPT, "--json"]) == 2
    raw = capsys.readouterr().out
    assert "tmrcpt1" not in raw
    assert json.loads(raw)["state"] == "grant_required"


@pytest.mark.usefixtures("dns_errors")
def test_full_order_and_recheck(profile, monkeypatch, tmp_path):
    request = bridge.cutover_request(PROMPT)
    uri = bridge.run_cutover(request, plan_only=True)["selected_uri"]
    monkeypatch.setenv("COTUTORIAL_DNS_GRANT", signed(uri))
    monkeypatch.setattr(auth, "lease_tellmesh_grant_hmac", lambda: "test-key")
    monkeypatch.setattr("socket.gethostbyname_ex", lambda _: (None, [], [IP]))
    actions = []
    old = ["ns1.premium.pl", "ns2.premium.pl"]

    def delegation(*_):
        ready = "delegate" in actions
        return {"confirmed": ready, "parents": [{"names": old}] * 2}

    def submit(tab, directory, domain, address, action):
        assert tab == "bound" and domain == "przyklad.pl" and address == IP
        actions.append(action)
        return {"state": "registrar_verified"}

    def run(cfg, directory, step, confirm):
        assert "delegate" in actions and cfg["challenge"] == "dns"
        assert confirm == f"{step}:przyklad.pl:{IP}"
        actions.append(step)
        for marker in ["issue", "dns-accepted"] if step == "issue" else ["continue"]:
            (directory / f"przyklad.pl.{marker}.attempt").touch(exist_ok=False)
        return {"state": "issuance_requested"}

    engine = SimpleNamespace(
        CutoverError=ValueError,
        OLD_NS=old,
        registrar=submit,
        delegation=delegation,
        run=run,
        readback=lambda tab, d, a, steps: all(s in actions for s in steps),
        domains_valid=Mock(),
        trusted=bool,
        tls_status=lambda *_: "continue" in actions,
    )
    monkeypatch.setattr(bridge, "_cutover_adapter", lambda _: engine)
    monkeypatch.setattr(bridge, "_cutover_web", lambda *_: True)
    monkeypatch.setattr(
        bridge,
        "_public_dns",
        lambda *_: {"system": {"przyklad.pl": "match", "www.przyklad.pl": "match"}},
    )
    monkeypatch.setattr(
        bridge,
        "browser_session",
        lambda **_: nullcontext(SimpleNamespace(curllm_tab="bound")),
    )
    monkeypatch.setattr(bridge, "premium_access", lambda *_: "verified")
    monkeypatch.setattr(bridge.time, "sleep", lambda _: None)
    for _ in range(2):
        assert bridge.run_cutover(request, plan_only=False)["state"] == "verified"
    assert actions == ["ns1", "ns2", "delegate", "issue", "continue"]


def test_reject_modified_adapter(tmp_path):
    code = tmp_path / "different.py"
    code.write_text("raise SystemExit(1)")
    with pytest.raises(bridge.AttachError, match="adapter_mismatch"):
        bridge._cutover_adapter(code)


@pytest.mark.usefixtures("dns_errors")
def test_inspection_is_public_only(profile, monkeypatch, capsys):
    engine = SimpleNamespace(
        domains_valid=Mock(),
        OLD_NS=("ns1.premium.pl", "ns2.premium.pl"),
        CutoverError=ValueError,
        delegation=lambda *_: {"confirmed": True},
        trusted=bool,
        tls_status=lambda *_: True,
        run=lambda *_: pytest.fail("unexpected write"),
    )
    monkeypatch.setattr(bridge, "_cutover_adapter", lambda _: engine)
    monkeypatch.setattr("socket.gethostbyname_ex", lambda _: (None, [], [IP]))
    monkeypatch.setattr(bridge, "_cutover_web", lambda *_: True)
    monkeypatch.setattr(
        bridge,
        "_public_dns",
        lambda *_: {"system": {"przyklad.pl": "match", "www.przyklad.pl": "match"}},
    )
    assert (
        cli.main(
            [
                "ask",
                "Sprawdź w premium.pl DNS i TLS domeny przyklad.pl na Plesku panel.pl",
                "--json",
            ]
        )
        == 0
    )
    data = json.loads(capsys.readouterr().out)
    assert data["state"] == "verified"
    assert not data["execution_allowed"]


@pytest.mark.usefixtures("dns_errors")
def test_grant_file_and_interrupted_submission(profile, monkeypatch, tmp_path):
    request = bridge.cutover_request(PROMPT)
    uri = bridge.run_cutover(request, plan_only=True)["selected_uri"]
    grants = tmp_path / "dns-grants"
    grants.mkdir()
    (grants / "przyklad.pl.tmrcpt").write_text(signed(uri))
    monkeypatch.setattr(auth, "lease_tellmesh_grant_hmac", lambda: "test-key")
    monkeypatch.setattr("socket.gethostbyname_ex", lambda _: (None, [], [IP]))
    engine = SimpleNamespace(
        domains_valid=Mock(),
        OLD_NS=("ns1.premium.pl", "ns2.premium.pl"),
        CutoverError=ValueError,
        delegation=lambda *_: {"confirmed": True},
        trusted=bool,
        tls_status=lambda *_: False,
        run=lambda *_: pytest.fail("replayed issue"),
    )
    monkeypatch.setattr(bridge, "_cutover_adapter", lambda _: engine)
    directory = tmp_path / "runs" / "dns-cutover" / "przyklad.pl"
    directory.mkdir(parents=True)
    (directory / "przyklad.pl.issue.attempt").touch()
    assert bridge.run_cutover(request, plan_only=False)["state"] == "reconcile"


@pytest.mark.usefixtures("dns_errors")
def test_partial_propagation_does_not_authorize_tls(tmp_path):
    target = ["ns1.przyklad.pl", "ns2.przyklad.pl"]
    cfg = {"domain": "przyklad.pl", "address": IP, "target": target}
    old = ["ns1.premium.pl", "ns2.premium.pl"]
    engine = SimpleNamespace(
        OLD_NS=old,
        delegation=lambda *_: {
            "confirmed": False,
            "parents": [{"names": old}, {"names": target}],
        },
    )
    assert (
        bridge._cutover_steps(
            engine,
            cfg,
            tmp_path,
            bridge.cutover_request(PROMPT),
            lambda: pytest.fail("write"),
            0,
            {},
        )
        == "dns_pending"
    )


@pytest.mark.parametrize("stale", ["system", "1.1.1.1"])
@pytest.mark.usefixtures("dns_errors")
def test_correct_origin_is_not_global_propagation(monkeypatch, tmp_path, stale):
    cfg = {
        "domain": "przyklad.pl",
        "address": IP,
        "target": ["ns1.przyklad.pl", "ns2.przyklad.pl"],
    }
    engine = SimpleNamespace(
        delegation=lambda *_: {"confirmed": True},
        trusted=bool,
        tls_status=lambda *_: True,
    )
    results = {"system": {"przyklad.pl": "match"}, "1.1.1.1": {"przyklad.pl": "match"}}
    results[stale]["przyklad.pl"] = "different"
    monkeypatch.setattr(bridge, "_public_dns", lambda *_: results)
    web = Mock(return_value=True)
    monkeypatch.setattr(bridge, "_cutover_web", web)
    evidence = {}
    status = bridge._cutover_steps(
        engine,
        cfg,
        tmp_path,
        {"inspect": True, "tls": True},
        lambda: pytest.fail("write"),
        0,
        evidence,
    )
    assert status == "propagation_pending"
    assert evidence["delegation"] and evidence["tls_trusted"]
    assert web.called == (stale != "system")


def test_dns_timeout_retries_only_observation(monkeypatch, dns_errors):
    waits = []
    monkeypatch.setattr(bridge.time, "sleep", waits.append)
    engine = SimpleNamespace(
        delegation=Mock(side_effect=[TimeoutError(), {"confirmed": True}])
    )
    assert bridge._observe_delegation(engine, "przyklad.pl", IP)["confirmed"]
    assert waits == [1]
    engine.delegation = Mock(side_effect=TimeoutError())
    with pytest.raises(bridge.AttachError, match="dns_timeout"):
        bridge._observe_delegation(engine, "przyklad.pl", IP)
    assert engine.delegation.call_count == 3
    engine.delegation = Mock(side_effect=ValueError("declaration changed"))
    with pytest.raises(ValueError):
        bridge._observe_delegation(engine, "przyklad.pl", IP)
    engine.delegation.assert_called_once()

    waits.clear()
    engine.delegation = Mock(side_effect=[dns_errors.Timeout(), {"confirmed": True}])
    assert bridge._observe_delegation(engine, "przyklad.pl", IP)["confirmed"]
    assert waits == [1]
    engine.delegation = Mock(side_effect=dns_errors.DNSException("permanent"))
    with pytest.raises(dns_errors.DNSException, match="permanent"):
        bridge._observe_delegation(engine, "przyklad.pl", IP)
    engine.delegation.assert_called_once()
