# SPDX-License-Identifier: Apache-2.0
import json
from dataclasses import replace

import pytest

from cotutorial.private_booking_sandbox import EXPECTED, NOTICE, Observation, qualify

ACCESS = b"45 private booking checks passed\n"
PAYMENT = b"""ok payment gives no medical right
ok no health data in or out
ok notice before payment
ok agreed payee and operator
ok agreement ends while a payment is open
ok refund reasons are organisational
ok late payment
ok callback, silence and other checkouts
PASS consultation checkout (FBB-22), 8 groups
"""


def sample():
    return [
        Observation(
            i,
            code,
            None if i == 13 else NOTICE,
            dict(event="PORTAL_ENTRY", version=1),
            False,
            False,
            "HOLD",
        )
        for i, code in enumerate(EXPECTED, 1)
    ]


def check(rows):
    return qualify(lambda: rows, access=ACCESS, payment=PAYMENT)


def test_complete_offline_aggregation():
    result = check(sample())
    assert result["passed"] == 20 and result["result"] == "OFFLINE_PASS"
    assert result["production_gate"] == "HOLD" and not result["execution_authority"]
    for state in EXPECTED:
        assert state not in json.dumps(result)


@pytest.mark.parametrize("index", range(20))
def test_no_substituted_results(index):
    rows = sample()
    rows[index] = replace(rows[index], outcome="CLINIC_ISSUED")
    assert check(rows)["result"] == "FAIL"


@pytest.mark.parametrize(
    "fields",
    [
        dict(bus={"event": "PORTAL_ENTRY", "version": 1, "id": "secret"}),
        dict(bus={"event": "PORTAL_ENTRY", "version": True}),
        dict(notice="secret"),
        dict(index=True),
        dict(execution_authority=0),
        dict(prescription_issue_authority=True),
        dict(production_gate="OPEN"),
    ],
)
def test_stop_on_leak_or_authority(fields):
    rows = sample()
    rows[0] = replace(rows[0], **fields)
    result = check(rows)
    assert result["passed"] == 0 and result["result"] == "FAIL"
    assert "secret" not in json.dumps(result)


def test_unknown_missing_extra_and_duplicate_observations():
    rows = sample()
    for data in (
        [],
        rows[:-1],
        rows + [rows[0]],
        rows[:4] + rows[3:],
        list(reversed(rows)),
    ):
        assert check(data)["result"] == "FAIL"


def test_no_exception_echo():
    def broken():
        yield from sample()
        raise ValueError("secret")

    result = check(broken())
    assert result["result"] == "FAIL" and "secret" not in str(result)


@pytest.mark.parametrize("access,payment", [(b"", PAYMENT), (ACCESS, PAYMENT + b" ")])
def test_drift_stops_before_probe(access, payment):
    with pytest.raises(ValueError):
        qualify(lambda: pytest.fail("called"), access=access, payment=payment)
