"""Tests for portal `/v1/runs` sync, workspace CORS & `/local/runs`, CLI `runs`, and CDP clone-browser fix."""
from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from cotutorial.cli import main as cotutorial_cli_main
from cotutorial.models import Tutorial, TutorialRun, TutorialStep
from cotutorial.portal_sync import list_local_runs, list_portal_executed_runs, save_executed_run_to_portal
from cotutorial.runner import save_run
from cotutorial.uribus_runtime import dispatch_uri_action
from cotutorial.workspace_server import create_workspace_server, dispatch_workspace_request


def test_clone_browser_uri_action_passes_correct_args(monkeypatch) -> None:
    calls = []

    def _fake_clone(browser: str, vm_name: str, *, dest_dir=None, home=None):
        calls.append((browser, vm_name))
        return {"browser": browser, "vm_name": vm_name, "open_tabs_count": 3, "snapshot_path": "/tmp/snap"}

    monkeypatch.setattr("cotutorial.uribus_runtime.execute_browser_clone_snapshot", _fake_clone)
    out = dispatch_uri_action({"uri": "vm://twinerd/clone-browser", "payload": {"browser": "chrome", "vm": "vm1"}}, yes=True, dry_run=False)
    assert out["status"] == "passed"
    assert calls == [("chrome", "vm1")]
    assert "3" in out["message"] and "/tmp/snap" in out["message"]


def test_portal_sync_and_workspace_runs_endpoints(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))
    tut = Tutorial(
        id="demo-sc",
        title="Demo Scenario ghp_secretToken12345678",
        summary="Test portal sync",
        steps=[TutorialStep(id="s1", title="Probe", actor="machine", kind="read", description="desc")],
    )
    run = TutorialRun(run_id="run_demo_1", tutorial_id="demo-sc", plan_hash="abc", overall_status="completed", step_results={"s1": {"status": "passed"}}, waves=[])
    save_run(run, tut)

    local_rows = list_local_runs()
    assert len(local_rows) == 1 and local_rows[0]["run_id"] == "run_demo_1"

    captured: list[dict] = []

    class _MockApi(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or "0"))
            body = json.loads(raw.decode("utf-8"))
            captured.append(body)
            out = {"schema": "cotutorial.run/v1", "created": True, "run": {"run_id": body["run_id"], "status": "executed", "reuse_url": f"https://user.cotutorial.com/?run={body['run_id']}&reuse=1#plan"}}
            data = json.dumps(out).encode("utf-8")
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            out = {"schema": "cotutorial.runs-list/v1", "runs": [{"run_id": "run_demo_1", "status": "executed"}], "total": 1}
            data = json.dumps(out).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = HTTPServer(("127.0.0.1", 0), _MockApi)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert cotutorial_cli_main(["runs", "--save", "run_demo_1", "--api-base", base, "--json"]) == 0
        assert captured and "[REDACTED" in captured[0]["title"]
        listed = list_portal_executed_runs(api_base=base)
        assert listed["total"] == 1 and listed["runs"][0]["run_id"] == "run_demo_1"

        # Workspace HTTP CORS + /local/runs
        ws = create_workspace_server(port=0, vm_name="default")
        ws_t = threading.Thread(target=ws.serve_forever, daemon=True)
        ws_t.start()
        try:
            ws_base = f"http://127.0.0.1:{ws.server_address[1]}"
            opt_req = urllib.request.Request(f"{ws_base}/local/runs", headers={"Origin": "https://user.cotutorial.com"}, method="OPTIONS")
            with urllib.request.urlopen(opt_req, timeout=5) as resp:
                assert resp.status == 204
                assert resp.headers.get("Access-Control-Allow-Origin") == "https://user.cotutorial.com"
            get_req = urllib.request.Request(f"{ws_base}/local/runs", headers={"Origin": "https://user.cotutorial.com"})
            with urllib.request.urlopen(get_req, timeout=5) as resp:
                ws_data = json.loads(resp.read().decode("utf-8"))
                assert ws_data["runs"][0]["run_id"] == "run_demo_1"
        finally:
            ws.shutdown()
            ws.server_close()
    finally:
        srv.shutdown()
        srv.server_close()

    # dispatch_workspace_request direct check for /local/runs
    st = create_workspace_server(port=0).workspace_state
    code, _, raw = dispatch_workspace_request(st, "GET", "/local/runs")
    assert code == 200 and json.loads(raw.decode("utf-8"))["runs"][0]["run_id"] == "run_demo_1"


def test_execute_browser_scenario_cdp_cleans_up_nonempty_profile(tmp_path: Path, monkeypatch) -> None:
    import types
    from cotutorial.portal_sync import execute_browser_scenario_cdp

    seen = {}

    class _FakeResp:
        def __init__(self, body):
            self._b = json.dumps(body).encode("utf-8")

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _FakeProc:
        def __init__(self, cmd, **kw):
            self.pid = 999999
            prof = [arg.split("=", 1)[1] for arg in cmd if arg.startswith("--user-data-dir=")][0]
            sub = Path(prof) / "Default"
            sub.mkdir(parents=True, exist_ok=True)
            (sub / "lockfile").write_text("locked", encoding="utf-8")
            seen["prof"] = prof

        def terminate(self):
            return None

        def wait(self, timeout=3):
            return 0

        def kill(self):
            return None

    fake_bin = tmp_path / "fake-chrome"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr("cotutorial.portal_sync.subprocess.Popen", _FakeProc)
    monkeypatch.setattr("cotutorial.portal_sync.urllib.request.urlopen", lambda *a, **k: _FakeResp([{"type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9/devtools/page/1"}]))
    monkeypatch.setattr("cotutorial.portal_sync._cdp_session_eval", lambda ws, cmds, timeout=15.0: [{"id": "open-url", "action": "navigate", "status": "passed", "result": {"title": "Portal"}}])
    monkeypatch.setattr("cotutorial.portal_sync.os.killpg", lambda pid, sig: (_ for _ in ()).throw(ProcessLookupError()))

    res = execute_browser_scenario_cdp("https://user.cotutorial.com", browser_bin=str(fake_bin), headless=True, save_portal=False)
    assert res["ok"] is True and res["overall_status"] == "completed"
    assert not Path(seen["prof"]).exists()
