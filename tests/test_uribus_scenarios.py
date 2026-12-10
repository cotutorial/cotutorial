"""Regression tests ensuring CLI UriBus scenarios are generic and include Plesk-to-Lockerless rotation."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_uribus_scenarios_are_generic_and_include_plesk_lockerless_rotation() -> None:
    raw = (ROOT / "src/cotutorial/data/uribus-scenarios.json").read_text(encoding="utf-8")
    for forbidden in ("jetson-867e", "prototypowanie.pl", "217.160.250.222", "linux-711b", "tom-sapletta", "info@"):
        assert forbidden not in raw, f"Personal identifier '{forbidden}' leaked into uribus-scenarios.json"
    data = json.loads(raw)
    ids = {t["id"] for t in data.get("templates", [])}
    assert "tellmesh-jetson-orin-to-oqllm" in ids
    assert "plesk-rotate-api-key-to-lockerless" in ids


def test_policy_disabled_lease_cascade_keeps_its_owner_boundaries() -> None:
    """The cascade scenario must stay honest: policy switches and check-shape decisions stay human."""
    data = json.loads((ROOT / "src/cotutorial/data/uribus-scenarios.json").read_text(encoding="utf-8"))
    templates = {t["id"]: t for t in data.get("templates", [])}
    scenario = templates["policy-disabled-lease-cascade"]

    steps = {s["id"]: s for s in scenario["steps"]}
    assert list(steps) == [
        "step-1-prove-the-cascade",
        "step-2-enable-idle-takeover",
        "step-3-retire-and-recheck",
        "step-4-decide-lone-required-check",
    ]

    human = {sid for sid, s in steps.items() if s["actor"] == "human"}
    assert human == {"step-2-enable-idle-takeover", "step-4-decide-lone-required-check"}
    for sid in human:
        assert steps[sid]["requires_grant"] is True, sid
        assert steps[sid]["boundary_code"], sid

    # The machine half must never be able to flip the policy or drop the last gate on its own.
    for sid in ("step-1-prove-the-cascade", "step-3-retire-and-recheck"):
        assert steps[sid]["actor"] == "machine"
    assert "rejectActiveScopeOverlap" in scenario["steps"][1]["description"]
