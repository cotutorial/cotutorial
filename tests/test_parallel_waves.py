"""Tests for parallel machine-step execution within DAG waves (max_workers)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from cotutorial.runner import run_tutorial


def _write_tutorial(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / f"{payload['id']}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _sleep_step(step_id: str, seconds: float, depends_on: list[str] | None = None) -> dict:
    py = sys.executable
    return {
        "id": step_id,
        "title": f"Sleep {step_id}",
        "actor": "machine",
        "kind": "read",
        "depends_on": list(depends_on or []),
        "requires_grant": False,
        "description": f"Run {step_id}",
        "probe": {
            "type": "shell",
            "command": (
                f"{py} -c 'import time; t0=time.time(); time.sleep({seconds}); "
                f"t1=time.time(); print(f\"OK_{step_id} {{t0:.6f}} {{t1:.6f}}\")'"
            ),
            "expect": {"exit": 0, "stdout_contains": f"OK_{step_id}"},
        },
        "actions": [],
        "bang_links": [],
        "bang_commands": [],
        "status": "pending",
    }


def _parse_window(stdout: str, step_id: str) -> tuple[float, float]:
    prefix = f"OK_{step_id} "
    for line in stdout.splitlines():
        if line.startswith(prefix):
            parts = line.split()
            return float(parts[1]), float(parts[2])
    raise AssertionError(f"Missing timing window for {step_id} in {stdout!r}")


def test_parallel_wave_executes_independent_machine_steps_concurrently(tmp_path):
    tutorial = {
        "schema": "cotutorial.tutorial/v1",
        "id": "parallel-wave-speedup",
        "title": "Parallel wave speedup",
        "summary": "Three independent wave-0 machine steps followed by wave-1 join.",
        "steps": [
            _sleep_step("a", 0.35),
            _sleep_step("b", 0.35),
            _sleep_step("c", 0.35),
            _sleep_step("join", 0.01, depends_on=["a", "b", "c"]),
        ],
    }
    path = _write_tutorial(tmp_path, tutorial)

    _, run = run_tutorial(
        str(path),
        executor="shell",
        allow_shell_probes=True,
        yes=True,
        use_llm=False,
        max_workers=3,
    )

    assert run.overall_status == "completed"
    assert list(run.step_results.keys()) == ["a", "b", "c", "join"]
    assert all(res.get("status") == "passed" for res in run.step_results.values())

    windows = {
        sid: _parse_window(run.step_results[sid]["stdout"], sid)
        for sid in ("a", "b", "c", "join")
    }
    # All three wave-0 steps overlapped in time (true parallel execution),
    # and the wave-1 join started only after all wave-0 steps completed.
    assert max(windows[s][0] for s in ("a", "b", "c")) < min(windows[s][1] for s in ("a", "b", "c"))
    assert windows["join"][0] >= max(windows[s][1] for s in ("a", "b", "c")) - 0.05


def test_parallel_wave_blocks_downstream_wave_when_sibling_fails(tmp_path):
    py = sys.executable
    tutorial = {
        "schema": "cotutorial.tutorial/v1",
        "id": "parallel-wave-fail-closed",
        "title": "Parallel wave fail closed",
        "summary": "Downstream step stays blocked when one wave-0 sibling fails.",
        "steps": [
            _sleep_step("ok1", 0.05),
            {
                "id": "fail1",
                "title": "Failing sibling",
                "actor": "machine",
                "kind": "read",
                "depends_on": [],
                "requires_grant": False,
                "description": "Always fails",
                "probe": {
                    "type": "shell",
                    "command": f"{py} -c 'import sys; sys.exit(1)'",
                    "expect": {"exit": 0},
                },
                "actions": [],
                "bang_links": [],
                "bang_commands": [],
                "status": "pending",
            },
            _sleep_step("downstream", 0.01, depends_on=["ok1", "fail1"]),
        ],
    }
    path = _write_tutorial(tmp_path, tutorial)

    _, run = run_tutorial(
        str(path),
        executor="shell",
        allow_shell_probes=True,
        yes=True,
        use_llm=False,
        max_workers=2,
    )

    assert run.overall_status == "blocked"
    assert run.step_results["ok1"]["status"] == "passed"
    assert run.step_results["fail1"]["status"] == "failed"
    assert "downstream" not in run.step_results


def test_parallel_wave_respects_env_var_and_rejects_invalid_max_workers(tmp_path, monkeypatch):
    tutorial = {
        "schema": "cotutorial.tutorial/v1",
        "id": "parallel-wave-env",
        "title": "Parallel wave env var",
        "summary": "Verify COTUTORIAL_MAX_WORKERS and validation.",
        "steps": [
            _sleep_step("x", 0.25),
            _sleep_step("y", 0.25),
            {
                "id": "human-gate",
                "title": "Operator approval",
                "actor": "human",
                "kind": "verify",
                "depends_on": ["x", "y"],
                "requires_grant": False,
                "description": "Wait for human",
                "actions": ["Approve"],
                "bang_links": [],
                "bang_commands": [],
                "status": "pending",
            },
        ],
    }
    path = _write_tutorial(tmp_path, tutorial)

    with pytest.raises(ValueError, match="max_workers"):
        run_tutorial(str(path), executor="shell", allow_shell_probes=True, yes=True, use_llm=False, max_workers=0)

    monkeypatch.setenv("COTUTORIAL_MAX_WORKERS", "2")
    _, run = run_tutorial(
        str(path),
        executor="shell",
        allow_shell_probes=True,
        yes=True,
        use_llm=False,
    )

    assert run.overall_status == "awaiting_human"
    assert run.step_results["x"]["status"] == "passed"
    assert run.step_results["y"]["status"] == "passed"
    wx = _parse_window(run.step_results["x"]["stdout"], "x")
    wy = _parse_window(run.step_results["y"]["stdout"], "y")
    assert max(wx[0], wy[0]) < min(wx[1], wy[1])


def test_cli_run_accepts_max_workers_flag(tmp_path, capsys):
    from cotutorial.cli import main

    tutorial = {
        "schema": "cotutorial.tutorial/v1",
        "id": "parallel-wave-cli",
        "title": "Parallel wave CLI flag",
        "summary": "Verify --max-workers CLI option executes wave-0 steps concurrently.",
        "steps": [
            _sleep_step("p1", 0.3),
            _sleep_step("p2", 0.3),
        ],
    }
    path = _write_tutorial(tmp_path, tutorial)

    rc = main([
        "run",
        "--executor", "shell",
        "--allow-shell-probes",
        "--yes",
        "--max-workers", "2",
        "--json",
        str(path),
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    run_data = payload["run"]
    assert run_data["overall_status"] == "completed"
    w1 = _parse_window(run_data["step_results"]["p1"]["stdout"], "p1")
    w2 = _parse_window(run_data["step_results"]["p2"]["stdout"], "p2")
    assert max(w1[0], w2[0]) < min(w1[1], w2[1])

