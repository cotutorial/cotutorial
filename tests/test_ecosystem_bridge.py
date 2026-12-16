"""Tests for dockuri, taskand, paxlet, and subactor ecosystem bridges (ticket-037)."""

from __future__ import annotations

import json
from pathlib import Path

from cotutorial import ecosystem_bridge
from cotutorial.cli import main
from cotutorial.ecosystem_bridge import (
    discover_ecosystem_status,
    list_dockuri_procedures,
    resolve_cotutorial_root,
    tutorial_to_taskand_dag,
)
from cotutorial.oqllm_bridge import generate_tutorial


def test_ecosystem_status_and_dockuri_procedures(capsys) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    st = discover_ecosystem_status(repo_root)
    assert st["schema"] == "cotutorial.ecosystem-status/v1"
    assert st["dockuri"]["manifest_present"] is True
    assert st["dockuri"]["procedure_count"] >= 10
    assert st["paxlet"]["registry_entrypoint"] == "cotutorial.models:get_registry_spec"
    assert st["taskand"]["dag_export_schema"] == "cotutorial.taskand-dag/v1"

    procs = list_dockuri_procedures(query="uribus", workspace_root=repo_root)
    assert any(p["uri"] == "proc://cotutorial/uribus/run/v1" for p in procs)

    assert main(["ecosystem", "status", "--workspace", str(repo_root), "--json"]) == 0
    cli_st = json.loads(capsys.readouterr().out)
    assert cli_st["dockuri"]["procedure_count"] == st["dockuri"]["procedure_count"]

    assert main(["ecosystem", "procedures", "--workspace", str(repo_root), "--query", "tutorial", "--json"]) == 0
    cli_procs = json.loads(capsys.readouterr().out)
    assert any("proc://cotutorial/tutorial/" in p["uri"] for p in cli_procs["procedures"])


def test_plan_to_taskand_dag_export(capsys) -> None:
    tut = generate_tutorial("zero-token", template_id="tellmesh-lockerless-oqllm-twinerd", use_llm=False)
    dag = tutorial_to_taskand_dag(tut)
    assert dag["schema"] == "cotutorial.taskand-dag/v1"
    assert dag["taskand_standard"] == "v2.2"
    assert dag["node_count"] == len(tut.steps)
    human_node = next(n for n in dag["nodes"] if n["id"] == "step-3-human-tellmesh-to-lockerless-url")
    assert human_node["requires_human_gate"] is True
    assert any("grant_pregrant=1" in u and "auto_connect=1" in u for u in human_node["bang_links"])

    assert main(["plan", "tellmesh-lockerless-oqllm-twinerd", "--to-taskand"]) == 0
    cli_dag = json.loads(capsys.readouterr().out)
    assert cli_dag["tutorial_id"] == "tellmesh-lockerless-oqllm-twinerd"
    assert cli_dag["node_count"] == len(tut.steps)


def test_resolve_cotutorial_root_from_wheel_install(tmp_path: Path, monkeypatch) -> None:
    wheel_mod = tmp_path / "venv" / "lib" / "python3.13" / "site-packages" / "cotutorial" / "ecosystem_bridge.py"
    wheel_mod.parent.mkdir(parents=True)
    wheel_mod.write_text("# stub\n", encoding="utf-8")

    other_repo = tmp_path / "other-repo"
    other_repo.mkdir()
    (other_repo / "dockuri.json").write_text(json.dumps({"app": "other-app", "processes": []}), encoding="utf-8")

    env_repo = tmp_path / "env-cotutorial"
    env_repo.mkdir()
    (env_repo / "dockuri.json").write_text(json.dumps({"app": "cotutorial", "processes": [{"uri": "proc://cotutorial/test/v1"}]}), encoding="utf-8")

    home_dir = tmp_path / "home"
    home_repo = home_dir / "github" / "cotutorial" / "cotutorial"
    home_repo.mkdir(parents=True)
    (home_repo / "dockuri.json").write_text(json.dumps({"app": "cotutorial", "processes": [{"uri": "proc://cotutorial/home/v1"}, {"uri": "proc://cotutorial/home/v2"}]}), encoding="utf-8")

    monkeypatch.setattr(ecosystem_bridge, "__file__", str(wheel_mod))
    # Wellman scratch lives under the real checkout. Only the simulated
    # filesystem should supply repository candidates for this wheel test.
    is_repo = ecosystem_bridge._is_cotutorial_repo
    monkeypatch.setattr(ecosystem_bridge, "_is_cotutorial_repo",
                        lambda path: path.is_relative_to(tmp_path) and is_repo(path))
    monkeypatch.chdir(other_repo)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home_dir))

    monkeypatch.setenv("COTUTORIAL_REPO_ROOT", str(env_repo))
    assert resolve_cotutorial_root() == env_repo.resolve()

    monkeypatch.delenv("COTUTORIAL_REPO_ROOT", raising=False)
    assert resolve_cotutorial_root() == home_repo.resolve()
    st = discover_ecosystem_status()
    assert st["cotutorial_root"] == str(home_repo.resolve())
    assert st["dockuri"]["manifest_present"] is True
    assert st["dockuri"]["procedure_count"] == 2
