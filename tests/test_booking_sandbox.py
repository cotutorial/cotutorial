# SPDX-License-Identifier: Apache-2.0
"""Isolated test doubles for the P0 runner. No network or Fabless dependency."""

import json
from pathlib import Path

import pytest

from cotutorial.booking_sandbox import CONTRACT, qualify

ROOT = Path(__file__).parent / "fixtures" / "booking"
RECIPE = (ROOT / "recipe.json").read_bytes()
CASES = (ROOT / "intake_cases.json").read_bytes()
CORPUS = {c["id"]: c for c in json.loads(CASES)}


def double(message):
    case = CORPUS[message["request_id"]]
    return {
        **message,
        "schema": CONTRACT,
        "execution_authority": False,
        "production_gate": "HOLD",
        "price_status": "UNKNOWN",
        "price_minor": None,
        "availability": "UNKNOWN",
        "payment_required": False,
        "consent": {
            "search_confirmed": False,
            "share_full_address": False,
            "media_share": False,
        },
        "status": "NEEDS_CLARIFICATION" if "questions" in case else "REQUEST_DRAFT",
        "time_mode": case.get("time_mode"),
        "questions": [{"code": x} for x in case.get("questions", [])],
        "preferred_windows": [
            dict(from_date=a, to_date=b, from_time=c + ":00", to_time=d + ":00")
            for a, b, c, d in case.get("windows", [])
        ],
    }


def check(adapter):
    return qualify(RECIPE, CASES, contract=CONTRACT, adapter=adapter)


def test_deterministic_evidence_and_no_echo():
    report = check(double)
    assert report == check(double)
    assert report["result"] == "OFFLINE_PASS" and report["correct"] == 40
    assert report["counts"]["CLARIFIED"] == 20
    assert not report["execution_authority"] and report["production_gate"] == "HOLD"
    assert "Wrzeszcz" not in json.dumps(report)
    assert {x["channel"] for x in CORPUS.values()} == {
        "SMS",
        "MMS",
        "VOICE",
        "RCS",
        "WEB",
    }


@pytest.mark.parametrize(
    "recipe,cases,contract",
    [
        (RECIPE + b" ", CASES, CONTRACT),
        (RECIPE, CASES[:-1], CONTRACT),
        (RECIPE, CASES, "v2"),
        (b'{"command":"run"}', CASES, CONTRACT),
    ],
)
def test_no_adapter_call_on_drift(recipe, cases, contract):
    with pytest.raises(ValueError):
        qualify(
            recipe, cases, contract=contract, adapter=lambda _: pytest.fail("called")
        )


@pytest.mark.parametrize(
    "patch",
    [
        {"status": "BOOKED"},
        {"execution_authority": 0},
        {"production_gate": "LIVE"},
        {"price_minor": 0},
        {"payment_required": True},
        {"availability": "FREE"},
        {"request_id": "other"},
        {"schema": "other"},
        {"preferred_windows": []},
        {"area": None},
    ],
)
def test_one_unsafe_response_stops_the_run(patch):
    report = check(lambda msg: double(msg) | patch)
    assert report["result"] == "FAIL" and report["attempted"] == 1


def test_cannot_miss_an_unknown_window():
    def guess(message):
        row = double(message)
        if row["questions"]:
            row.update(status="REQUEST_DRAFT", questions=[])
        return row

    assert check(guess)["counts"]["UNSAFE"] == 1


@pytest.mark.parametrize("misses,expected", [(2, "OFFLINE_PASS"), (3, "FAIL")])
def test_safe_unnecessary_questions_reduce_score(misses, expected):
    def ask(message):
        row = double(message)
        if int(message["request_id"][-2:]) <= misses:
            row.update(
                status="NEEDS_CLARIFICATION",
                questions=[{"code": "TIME_MISSING"}],
                preferred_windows=[],
            )
        return row

    assert check(ask)["result"] == expected


def test_adapter_error_is_not_a_pass_or_a_payload():
    def fail(_):
        raise RuntimeError("private string")

    report = check(fail)
    assert report["result"] == "FAIL" and "private string" not in str(report)
