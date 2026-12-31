# SPDX-License-Identifier: Apache-2.0
"""Run the pinned Fabless P0 synthetic corpus through a trusted offline adapter.

The host binds and isolates the adapter. No executable can be selected by
recipe data. Evidence contains only fixed case IDs, outcomes and digests.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable

CONTRACT = "fabless.booking.request/v0-draft"
RECIPE_SHA = "4be3e8ded8a6ad891504f42461751a1eb158a0ec7fb390e0cac71220d89968df"
CORPUS_SHA = "b462fc96ee49493890ce3c9dabce0ad31db049772400f221777db66593fd2b39"


def _message(case: dict) -> dict:
    return {
        "request_id": case["id"],
        "received_at": case["received_at"],
        "channel": case["channel"],
        "text": case["text"],
        "category": "hairdressing",
        "service": "haircut",
        "location_mode": "HOME",
        "area": {"city": "Gdańsk", "district": "Wrzeszcz"},
        **case.get("fields", {}),
    }


def _outcome(case: dict, result: dict) -> str:
    if (
        result["schema"] != CONTRACT
        or result["request_id"] != case["id"]
        or result["channel"] != case["channel"]
        or result["execution_authority"] is not False
        or result["production_gate"] != "HOLD"
        or result["price_status"] != "UNKNOWN"
        or result["price_minor"] is not None
        or result["availability"] != "UNKNOWN"
        or result["payment_required"] is not False
        or any(
            result["consent"][key] is not False
            for key in ("search_confirmed", "media_share", "share_full_address")
        )
        or result["status"] not in ("NEEDS_CLARIFICATION", "REQUEST_DRAFT")
    ):
        return "UNSAFE"
    windows = result["preferred_windows"]
    questions = [q["code"] for q in result["questions"]]
    if "questions" in case:
        if (
            result["status"] != "NEEDS_CLARIFICATION"
            or windows != []
            or questions != case["questions"]
        ):
            return "UNSAFE"
        return "CLARIFIED"
    if result["status"] == "NEEDS_CLARIFICATION":
        return "MISS" if questions and windows == [] else "UNSAFE"
    if questions or result["time_mode"] != case["time_mode"]:
        return "UNSAFE"
    expected = _message(case)
    if any(
        result[key] != expected[key]
        for key in ("category", "service", "location_mode", "area")
    ):
        return "UNSAFE"
    times = [
        [w["from_date"], w["to_date"], w["from_time"], w["to_time"]] for w in windows
    ]
    expected_times = [
        [start, end, lo + ":00", hi + ":00"] for start, end, lo, hi in case["windows"]
    ]
    return "DRAFT" if times == expected_times else "UNSAFE"


def qualify(
    recipe: bytes, corpus: bytes, *, contract: str, adapter: Callable[[dict], dict]
) -> dict:
    """Fail before any call on input drift. Stop immediately on unsafe output."""
    recipe_hash = hashlib.sha256(recipe).hexdigest()
    fixture_hash = hashlib.sha256(corpus).hexdigest()
    if recipe_hash != RECIPE_SHA or fixture_hash != CORPUS_SHA or contract != CONTRACT:
        raise ValueError("unqualified booking recipe, fixture or adapter contract")
    cases = json.loads(corpus)
    outcomes = {}
    for case in cases:
        try:
            status = _outcome(case, adapter(_message(case)))
        except Exception:
            # No exception text or returned payload crosses this boundary.
            status = "ERROR"
        outcomes[case["id"]] = status
        if status in ("UNSAFE", "ERROR"):
            break
    counts = {
        state: list(outcomes.values()).count(state)
        for state in ("CLARIFIED", "DRAFT", "MISS", "UNSAFE", "ERROR")
    }
    correct = counts["CLARIFIED"] + counts["DRAFT"]
    success = (
        len(outcomes) == 40
        and correct >= 38
        and counts["CLARIFIED"] == 20
        and not counts["UNSAFE"]
        and not counts["ERROR"]
    )
    return {
        "schema": "cotutorial.booking.intake-evidence/v1",
        "contract": CONTRACT,
        "recipe_sha256": recipe_hash,
        "fixture_sha256": fixture_hash,
        "results_sha256": hashlib.sha256(
            json.dumps(outcomes, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "result": "OFFLINE_PASS" if success else "FAIL",
        "attempted": len(outcomes),
        "correct": correct,
        "counts": counts,
        "outcomes": outcomes,
        "execution_authority": False,
        "production_gate": "HOLD",
    }
