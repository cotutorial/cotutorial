"""An allowlist entry that no step declares is reported, not silently ignored (ticket-062)."""

from __future__ import annotations

from cotutorial.cli import _unused_allowlist_entries
from cotutorial.models import Tutorial


def _tutorial() -> Tutorial:
    return Tutorial.from_dict(
        {
            "id": "allow",
            "title": "t",
            "steps": [
                {"id": "step-1", "title": "S1", "command": "echo a"},
                {"id": "step-2", "title": "S2", "actor": "human", "kind": "manual", "description": "gate"},
            ],
        }
    )


def test_used_entry_is_not_reported() -> None:
    assert _unused_allowlist_entries(_tutorial(), ("echo a",)) == []


def test_typo_is_reported() -> None:
    assert _unused_allowlist_entries(_tutorial(), ("echo a", "echo b")) == ["echo b"]


def test_binding_for_unknown_step_is_reported() -> None:
    assert _unused_allowlist_entries(_tutorial(), ("step-9=echo a",)) == ["step-9=echo a"]


def test_binding_for_known_step_is_not_reported() -> None:
    assert _unused_allowlist_entries(_tutorial(), ("step-1=echo a",)) == []


def test_empty_allowlist_reports_nothing() -> None:
    assert _unused_allowlist_entries(_tutorial(), ()) == []
