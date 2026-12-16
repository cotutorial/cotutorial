from __future__ import annotations

import json
from pathlib import Path

import pytest

from cotutorial.models import Tutorial, TutorialRun
from cotutorial.runner import load_run, runs_directory, save_run


def _sample_tutorial_and_run(run_id: str = "run_demo-fallback_1234abcd", status: str = "awaiting_human") -> tuple[Tutorial, TutorialRun]:
    tut = Tutorial.from_dict(
        {
            "schema": "cotutorial.tutorial/v1",
            "id": "demo-fallback",
            "title": "Demo Fallback",
            "summary": "Verify cross-CWD run resume",
            "generator": "pytest",
            "tags": ["test"],
            "steps": [
                {
                    "id": "step-1",
                    "title": "Human gate",
                    "actor": "human",
                    "kind": "manual",
                    "description": "Wait for human",
                    "depends_on": [],
                }
            ],
        }
    )
    run = TutorialRun(
        run_id=run_id,
        tutorial_id=tut.id,
        plan_hash="sha256:0000",
        overall_status=status,
        step_results={"step-1": {"status": status}},
        waves=[{"wave": 0, "steps": ["step-1"]}],
        oqllm_analysis=None,
    )
    return tut, run


def _save_global(tut: Tutorial, run: TutorialRun, fake_home: Path) -> Path:
    # Wellman puts tmp_path inside the checkout. Use the filesystem root only
    # for repository discovery and verify the write stays in the fake home.
    outside = Path(fake_home.anchor)
    assert runs_directory(outside) == fake_home / ".config" / "cotutorial" / "runs"
    return save_run(run, tut, base=outside)


def test_load_run_falls_back_to_global_and_save_syncs_existing_global(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    repo_dir = tmp_path / "repo"
    fake_home.mkdir()
    (repo_dir / ".git").mkdir(parents=True)

    monkeypatch.delenv("COTUTORIAL_RUNS_DIR", raising=False)
    monkeypatch.setattr(Path, "home", lambda: fake_home)

    tut, run = _sample_tutorial_and_run()
    saved_global = _save_global(tut, run, fake_home)
    expected_global = fake_home / ".config" / "cotutorial" / "runs" / f"{run.run_id}.json"
    assert saved_global == expected_global
    assert expected_global.is_file()

    # Calling from inside a git repo falls back to the global run file.
    loaded_tut, loaded_run = load_run(run.run_id, base=repo_dir)
    assert loaded_tut.id == tut.id
    assert loaded_run.run_id == run.run_id
    assert loaded_run.overall_status == "awaiting_human"

    # Resuming/saving from inside the git repo keeps the existing global copy updated too.
    updated_run = TutorialRun(
        run_id=run.run_id,
        tutorial_id=tut.id,
        plan_hash=run.plan_hash,
        overall_status="passed",
        step_results={"step-1": {"status": "passed"}},
        waves=run.waves,
        oqllm_analysis=None,
    )
    saved_repo = save_run(updated_run, tut, base=repo_dir)
    expected_repo = repo_dir / ".subactor" / "recovery" / "cotutorial" / "runs" / f"{run.run_id}.json"
    assert saved_repo == expected_repo
    assert json.loads(expected_repo.read_text(encoding="utf-8"))["run"]["overall_status"] == "passed"
    assert json.loads(expected_global.read_text(encoding="utf-8"))["run"]["overall_status"] == "passed"


def test_load_run_with_explicit_env_does_not_fall_back_and_reports_searched_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    override_dir = tmp_path / "custom-runs"
    repo_dir = tmp_path / "repo"
    fake_home.mkdir()
    override_dir.mkdir()
    (repo_dir / ".git").mkdir(parents=True)

    monkeypatch.setattr(Path, "home", lambda: fake_home)
    monkeypatch.delenv("COTUTORIAL_RUNS_DIR", raising=False)

    tut, run = _sample_tutorial_and_run("run_isolated_abcd1234")
    _save_global(tut, run, fake_home)

    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(override_dir))
    with pytest.raises(FileNotFoundError, match=r"searched:"):
        load_run(run.run_id, base=repo_dir)

    monkeypatch.delenv("COTUTORIAL_RUNS_DIR", raising=False)
    with pytest.raises(FileNotFoundError) as exc_info:
        load_run("run_nonexistent_9999", base=repo_dir)
    msg = str(exc_info.value)
    assert str(repo_dir / ".subactor" / "recovery" / "cotutorial" / "runs") in msg
    assert str(fake_home / ".config" / "cotutorial" / "runs") in msg
