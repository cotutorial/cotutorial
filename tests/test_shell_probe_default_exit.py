"""A shell probe without an EXPECT exit clause must still require exit 0 (ticket-155)."""
from __future__ import annotations

import sys

from cotutorial.runner import execute_read_probe

PY = sys.executable


def _probe(code: int, **expect: object) -> dict:
    probe: dict = {"type": "shell", "command": f'{PY} -c "import sys; print(\'out\'); sys.exit({code})"'}
    if expect:
        probe["expect"] = expect
    return probe


def test_nonzero_exit_without_expect_fails() -> None:
    res = execute_read_probe(_probe(2), allow_shell=True)
    assert res["status"] == "failed"
    assert "EXPECT exit 0, got 2" in res["message"]


def test_zero_exit_without_expect_passes() -> None:
    assert execute_read_probe(_probe(0), allow_shell=True)["status"] == "passed"


def test_stdout_clause_alone_still_requires_exit_zero() -> None:
    res = execute_read_probe(_probe(1, stdout_contains="out"), allow_shell=True)
    assert res["status"] == "failed"
    assert "EXPECT exit 0, got 1" in res["message"]


def test_declared_nonzero_exit_is_honoured() -> None:
    assert execute_read_probe(_probe(3, exit=3), allow_shell=True)["status"] == "passed"
    assert execute_read_probe(_probe(0, exit=3), allow_shell=True)["status"] == "failed"
