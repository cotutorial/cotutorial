"""Contract tests for the Google scan and the shared read-only guide."""

from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest

from cotutorial import google_pay_scan as scan
from cotutorial import scan_progress as progress
from cotutorial import twinerd_bridge as bridge
from cotutorial.cli import main
from cotutorial.models import Tutorial, TutorialRun, TutorialStep
from cotutorial.portal_sync import list_local_runs
from cotutorial.runner import load_run
from cotutorial.workspace_server import WorkspaceAppState, dispatch_workspace_request


@pytest.fixture
def runs(monkeypatch, tmp_path):
    root = tmp_path / "runs"
    root.mkdir(mode=0o775)
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(root))
    return root


def new_progress():
    return progress.ScanProgress(
        SimpleNamespace(year=2026, vm="default", source="payments")
    )


def workspace():
    code, _, body = dispatch_workspace_request(
        WorkspaceAppState(), "GET", "/local/runs"
    )
    assert code == 200
    return json.loads(body)["runs"]


def test_progress_during_real_collection_and_after_restart(runs, monkeypatch, tmp_path):
    state = new_progress()
    args = SimpleNamespace(year=2026, source="payments", max_pages=5)
    row = {"id": "order-secret", "date": "2026-03-01", "text": "Private shop 12.34 EUR"}

    def pages(*a):
        yield [row]
        current = workspace()[0]
        assert current["overall_status"] == "running"
        assert current["step_results"]["payments"]["records"] == 1
        assert "Wpisy 1" in state.guide.read_text()
        yield [row, dict(row, id="second-order")]

    monkeypatch.setattr(scan.tw, "pages", pages)
    result = scan.scan(None, tmp_path, args, "private-account", state)
    state.finish(result)
    current = progress.read_status(state.run_id)
    assert workspace() == [current]
    assert current["overall_status"] == "completed"
    step = current["step_results"]["payments"]
    assert (step["pages"], step["records"], step["repeated"], step["rejected"]) == (
        2,
        2,
        1,
        0,
    )
    page = state.guide.read_text()
    assert "Powtórzenia 1" in page and "UTC" in page and state.run_id in page
    assert "<script" not in page
    path = state.directory / (state.run_id + ".json")
    for private in [
        "Private shop",
        "12.34",
        "private-account",
        "order-secret",
        "second-order",
    ]:
        assert private not in page + path.read_text() + json.dumps(current)
    assert all(f.stat().st_mode & 0o777 == 0o600 for f in [path, state.guide])
    with pytest.raises(ValueError, match="Read-only"):
        load_run("google-scans/" + state.run_id)


@pytest.mark.parametrize(
    "reason,overall",
    [
        ("login_required", "awaiting_human"),
        ("page_limit", "partial"),
        ("account_unverified", "partial"),
        ("rate_limited", "partial"),
        ("parse_incomplete", "partial"),
    ],
)
def test_interrupted_scan(runs, reason, overall):
    state = new_progress()
    state.finish(
        {
            "status": "partial",
            "sources": {"payments": {"status": reason, "pages": 1, "rejected": 1}},
        }
    )
    row = workspace()[0]
    assert row["overall_status"] == overall
    assert row["step_results"]["payments"]["reason"] == reason
    assert "Odrzucone 1" in state.guide.read_text()


def test_login_status_never_restarts_browser(runs, monkeypatch, capsys):
    monkeypatch.setattr(scan.tw, "login", lambda vm: None)
    assert main(["google-scan", "--login"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["overall_status"] == "awaiting_human"
    monkeypatch.setattr(
        scan.tw, "browser", lambda vm: pytest.fail("status opened a browser")
    )
    assert main(["google-scan", "--status", out["run_id"]]) == 2
    row = json.loads(capsys.readouterr().out)
    assert row["reason"] == "sign_in_then_close_twinerd_chrome"
    assert all(s["status"] == "not_scanned" for s in row["step_results"].values())
    assert len(list_local_runs()) == 1


def test_successful_cli_and_empty_evidence(runs, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(scan.tw, "browser", lambda vm: nullcontext(None))
    monkeypatch.setattr(scan.tw, "profile", lambda vm: tmp_path / "browser")
    monkeypatch.setattr(scan, "identity", lambda *a: "private")
    monkeypatch.setattr(scan.tw, "pages", lambda *a: iter([[]]))
    assert main(["google-scan", "--year", "2026"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert main(["google-scan", "--status", out["run_id"]]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["overall_status"] == "completed" and len(row["step_results"]) == 5
    assert all(
        s["records"] == 0 and s["pages"] == 1 for s in row["step_results"].values()
    )


def test_stale_is_a_read_only_projection(runs, monkeypatch):
    state = new_progress()
    state.page("payments", {"records": 1, "pages": 1})
    path = state.directory / (state.run_id + ".json")
    before = path.read_bytes()
    saved = progress.read_status(state.run_id)["saved_at"]
    monkeypatch.setattr(progress, "time", SimpleNamespace(time=lambda: saved + 301))
    row = workspace()[0]
    assert row["overall_status"] == row["step_results"]["payments"]["status"] == "STALE"
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "field",
    [
        "run_id",
        "plan_hash",
        "tutorial_id",
        "missing_digest",
        "missing_results",
        "future",
        "invalid_json",
    ],
)
def test_invalid_or_unbound_results_are_unknown(runs, field):
    state = new_progress()
    state.finish(
        {
            "status": "complete",
            "sources": {"payments": {"status": "complete", "pages": 1}},
        }
    )
    path = state.directory / (state.run_id + ".json")
    doc = json.loads(path.read_text())
    del doc["snapshot_sha256"]
    if field == "future":
        doc["saved_at"] += 86400
    elif field == "missing_results":
        doc["run"]["step_results"] = {}
    elif field in doc["run"]:
        doc["run"][field] = "unrelated"
    if field != "missing_digest":
        doc["snapshot_sha256"] = progress._digest(doc)
    path.write_text("{" if field == "invalid_json" else json.dumps(doc))
    assert progress.read_status(state.run_id)["overall_status"] == "UNKNOWN"
    assert workspace()[0]["overall_status"] == "UNKNOWN"


def test_exact_lookup_and_missing_evidence(runs):
    state = new_progress()
    other = new_progress()
    assert state.run_id != other.run_id
    assert progress.read_status("../" + state.run_id)["overall_status"] == "UNKNOWN"
    with pytest.raises(ValueError):
        state.finish({"status": "complete", "sources": {}})
    with pytest.raises(ValueError):
        state.source("payments", {"status": "complete", "pages": 0})
    assert progress.read_status(other.run_id)["overall_status"] == "running"
    assert len(list_local_runs(limit=1)) == 1


def test_guide_shows_only_bound_run_and_active_step():
    tut = Tutorial(
        "test",
        "Example",
        "",
        [
            TutorialStep("one", "Read", "machine", "read", "", status="completed"),
            TutorialStep("two", "Confirm", "human", "manual", ""),
        ],
    )
    run = TutorialRun(
        "run_example",
        "test",
        tut.compute_plan_hash(),
        "awaiting_human",
        {"one": {"status": "passed"}, "two": {"status": "awaiting_human"}},
        [],
    )
    html = bridge.render_browser_guide_html(tut, run)
    assert 'class="step human active" id="step-two"' in html
    assert "Migawka" in html and "run_example" in html and "awaiting_human" in html
    for invalid in [
        None,
        replace(run, plan_hash="old"),
        replace(run, tutorial_id="other"),
    ]:
        html = bridge.render_browser_guide_html(tut, invalid)
        assert (
            "UNKNOWN" in html and "completed" not in html and "run_example" not in html
        )
    tut.steps[0].actor = "human"
    assert "UNKNOWN" in bridge.render_browser_guide_html(tut, run)


def test_storage_interruption_does_not_leave_running_step(runs):
    state = new_progress()
    state.page("payments", {"records": 3, "pages": 1})
    state.finish({"status": "blocked", "reason": "unsafe_output"})
    row = progress.read_status(state.run_id)
    assert row["overall_status"] == "blocked"
    assert row["step_results"]["payments"]["reason"] == "scan_interrupted"
    assert row["step_results"]["payments"]["records"] == 3


def test_revoked_access_and_symlink_are_unknown(runs):
    state = new_progress()
    path = state.directory / (state.run_id + ".json")
    path.chmod(0o644)
    assert progress.read_status(state.run_id)["overall_status"] == "UNKNOWN"
    path.chmod(0o600)
    target = path.rename(path.with_suffix(".backup"))
    path.symlink_to(target)
    assert progress.read_status(state.run_id)["overall_status"] == "UNKNOWN"
