"""Tests for cotutorial zero-token TellMesh -> Lockerless -> OQLLM Twinerd workflow (ticket-017)."""

from __future__ import annotations

import json
import urllib.parse

from cotutorial.cli import main
from cotutorial.oqllm_bridge import generate_tutorial
from cotutorial.secret_relay import build_tellmesh_zero_token_connect_plan


def test_builtin_template_tellmesh_lockerless_oqllm_exists() -> None:
    tut = generate_tutorial(
        "zero-token tellmesh lockerless oqllm twinerd",
        template_id="tellmesh-lockerless-oqllm-twinerd",
        use_llm=False,
    )
    step_ids = [s.id for s in tut.steps]
    assert "step-3-human-tellmesh-to-lockerless-url" in step_ids
    assert "step-4-probe-lockerless-tellmesh-entry" in step_ids
    manual = next(s for s in tut.steps if s.id == "step-3-human-tellmesh-to-lockerless-url")
    assert manual.actor == "human"
    assert len(manual.bang_links) == 1
    assert any(
        "save_to=lockerless" in u
        and "lockerless_entry=tellmesh-oqllm-cli" in u
        and "grant_pregrant=1" in u
        and "auto_connect=1" in u
        for u in manual.bang_links
    )


def test_zero_token_connect_plan_and_cli_no_secrets(capsys) -> None:
    plan = build_tellmesh_zero_token_connect_plan(device_id="linux-711b", entry_name="tellmesh-oqllm-cli", check=False)
    assert plan["schema"] == "cotutorial.tellmesh-lockerless-zero-token/v1"
    parsed = urllib.parse.urlparse(plan["connect_url"])
    q = urllib.parse.parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "tellmesh.com"
    assert q["device"] == ["linux-711b"]
    assert q["scope"] == ["update"]
    assert q["save_to"] == ["lockerless"]
    assert q["lockerless_entry"] == ["tellmesh-oqllm-cli"]
    assert q["auto_redirect"] == ["1"]
    assert q["grant_pregrant"] == ["1"]
    assert q["auto_connect"] == ["1"]
    assert q["pregrant_effect"] == ["read"]
    assert q["return_to"] == ["https://user.oqllm.com/"]
    assert "hsc_" not in plan["connect_url"]
    assert "lk_svc_" not in plan["connect_url"]

    rc = main(["twinerd", "zero-token-connect", "--device-id", "linux-711b", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["device_id"] == "linux-711b"
    assert out["probes"]["checked"] is False
