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
