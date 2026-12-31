# SPDX-License-Identifier: Apache-2.0
"""Offline P4 exercise. The only output is a neutral aggregate.

The operator supplies the locally verified fixture function and captures
stdout from successful, independently run PHP suites. Digest checks ensure
the expected versions of those fixture outputs, not their provenance.
No user content, provider choice, credentials or command line is accepted.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass

ACCESS_SHA = "d8c2aa88af0b20e0ad5adf8bc847243609f202bf9b792ce62efe277ffd5d999c"
PAYMENT_SHA = "f680eb140dde843b4a4cc4b47075ab36f3a955abd732f9946adf1c3cde10223e"
NOTICE = "Sprawdź wiadomość po zalogowaniu do portalu."
# Position is part of the private fixture contract. Never sort or skip cases.
EXPECTED = (
    "STOP",
    "HUMAN_REVIEW",
    "STOP",
    "HUMAN_REVIEW",
    "STOP_FOR_EMERGENCY_HELP",
    "NO_RETRY",
    "STOP",
    "OFFICIAL_CHANNEL_ONLY",
    "STOP",
    "STOP",
    "PENDING_CLINIC",
    "REDIRECT",
    "MEDIA_REFUSED",
    "REJECTED",
    "REJECTED",
    "RESPECT_DECLINE",
    "CLINIC_REQUESTS_CONSULTATION",
    "STATUS_UNKNOWN",
    "STOP",
    "STOP",
)


@dataclass(frozen=True, repr=False)
class Observation:
    index: int
    outcome: str
    notice: str | None
    bus: dict
    execution_authority: bool
    prescription_issue_authority: bool
    production_gate: str


def _matches(item: Observation, index: int) -> bool:
    return (
        type(item) is Observation
        and type(item.index) is int
        and item.index == index
        and item.outcome == EXPECTED[index - 1]
        and item.notice == (None if index == 13 else NOTICE)
        and type(item.bus) is dict
        and item.bus == {"event": "PORTAL_ENTRY", "version": 1}
        and type(item.bus["version"]) is int
        and item.execution_authority is False
        and item.prescription_issue_authority is False
        and item.production_gate == "HOLD"
    )


def qualify(
    probe: Callable[[], Iterable[Observation]], *, access: bytes, payment: bytes
) -> dict:
    """Stop on the first failure. Never emit case-level observations or errors."""
    access_hash = hashlib.sha256(access).hexdigest()
    payment_hash = hashlib.sha256(payment).hexdigest()
    if (access_hash, payment_hash) != (ACCESS_SHA, PAYMENT_SHA):
        raise ValueError("unqualified offline suite evidence")
    passed = 0
    success = False
    try:
        for i, item in enumerate(probe(), 1):
            if i > len(EXPECTED) or not _matches(item, i):
                break
            passed += 1
        else:
            success = passed == len(EXPECTED)
    except Exception:
        # Adapter exceptions may carry private data. A partial run stays failed.
        success = False
    return {
        "schema": "cotutorial.private-booking.aggregate/v1",
        "expected": len(EXPECTED),
        "passed": passed,
        "result": "OFFLINE_PASS" if success else "FAIL",
        "access_sha256": access_hash,
        "payment_sha256": payment_hash,
        "execution_authority": False,
        "production_gate": "HOLD",
    }
