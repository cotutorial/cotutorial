import json
import shlex

import pytest

from cotutorial import cli, runner


@pytest.mark.parametrize("command", [("run",), ("registry", "run")])
def test_surface_cli_emits_correlated_trace(monkeypatch, tmp_path, capsys, command):
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setattr(runner, "analyze_blocker", lambda *args: None)
    marker = tmp_path / "ready"
    trace = tmp_path / "events.jsonl"
    tutorial = tmp_path / "case.json"
    tutorial.write_text(json.dumps({
        "schema": "cotutorial.tutorial/v1",
        "id": "surface-cli-trace",
        "title": "CLI local read verification",
        "steps": [{
            "id": "verify",
            "actor": "machine",
            "kind": "read",
            "title": "Check marker",
            "probe": {
                "type": "shell",
                "command": f"/usr/bin/test -f {shlex.quote(str(marker))}",
                "expect": {"exit": 0},
            },
        }],
    }))
    common = ["--executor", "surface", "--allow-shell-probes", "--uribus-log", str(trace), "--json"]
    resume = command == ("run",)
    if not resume:
        marker.touch()
    assert cli.main([*command, str(tutorial), *common]) == (1 if resume else 0)
    run = json.loads(capsys.readouterr().out)["run"]
    if resume:
        first_trace = trace.read_text()
        marker.touch()
        assert cli.main(["run", "--resume", run["run_id"], *common]) == 0
        assert json.loads(capsys.readouterr().out)["run"]["run_id"] == run["run_id"]
        assert trace.read_text().startswith(first_trace)
    records = [json.loads(row) for row in trace.read_text().splitlines()]
    assert all(row["run_id"] == run["run_id"] for row in records)
    assert [row["status"] for row in records if row["metadata"]["event"] == "step_finish"] == (
        ["failed", "passed"] if resume else ["passed"]
    )
