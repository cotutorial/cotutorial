import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from cotutorial.models import Tutorial
from cotutorial.portal_sync import (
    list_user_registry_tutorials,
    save_executed_run_to_portal,
    save_user_registry_tutorial,
    tutorial_from_registry_doc,
)
from cotutorial.urirun_gate import evaluate_urirun_acceptance


def test_registry_command_steps_become_gate_accepted_shell_actions() -> None:
    doc = {
        "schema": "cotutorial.plan/v1",
        "id": "cmd-flow",
        "title": "Command Flow",
        "steps": [
            {
                "id": "probe",
                "title": "Probe",
                "actor": "machine",
                "kind": "read",
                "command": "set -e\necho probe",
            },
            {
                "id": "open",
                "title": "Open URL",
                "actor": "human",
                "kind": "manual",
                "command": "open 'https://example.com'",
            },
        ],
    }
    tut = Tutorial.from_dict(tutorial_from_registry_doc(doc))
    probe = tut.steps[0]
    assert probe.kind == "write"
    assert probe.actions == [
        {
            "uri": "shell://local/exec",
            "payload": {"command": "set -e\necho probe", "shell": True, "timeout_seconds": 3600},
        }
    ]
    gate = evaluate_urirun_acceptance(tut)
    assert gate["accepted"] is True, gate["violations"]


def test_user_registry_tutorial_sync_attaches_personauth_bearer_and_redacts(tmp_path: Path, monkeypatch) -> None:
    fake_bearer = "pa_" + "at_test_token_1234567890"
    cred_file = tmp_path / "creds.json"
    cred_file.write_text(json.dumps({"access_token": fake_bearer, "email": "u@example.com"}), encoding="utf-8")
    monkeypatch.setenv("COTUTORIAL_CREDENTIALS_PATH", str(cred_file))

    captured: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            captured.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path == "/v1/user/tutorials":
                self.wfile.write(json.dumps({"schema": "cotutorial.user-tutorial/v1", "created": True, "tutorial": body}).encode("utf-8"))
            else:
                self.wfile.write(json.dumps({"schema": "cotutorial.run/v1", "created": True, "run": {"run_id": body["run_id"]}}).encode("utf-8"))

        def do_GET(self):
            captured.append({"path": self.path, "auth": self.headers.get("Authorization")})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"schema": "cotutorial.user-tutorials/v1", "total": 1, "tutorials": [{"id": "priv-deploy"}]}).encode("utf-8"))

        def log_message(self, format, *args):
            return

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        fake_pat = "ghp_" + "1234567890abcdef12"
        saved = save_user_registry_tutorial(
            {
                "id": "priv-deploy",
                "title": "Private Zero-Token Deploy",
                "summary": f"No secret: {fake_pat}",
                "steps": [{"id": "s1", "title": "Deploy", "command": "cotutorial verify tellmesh-zero-token-lockerless-oqllm"}],
            },
            visibility="private",
            api_base=base,
        )
        assert saved["created"] is True
        assert saved["tutorial"]["visibility"] == "private"
        assert "[REDACTED:GITHUB_TOKEN]" in saved["tutorial"]["summary"]

        listed = list_user_registry_tutorials(visibility="private", api_base=base)
        assert listed["total"] == 1

        run_saved = save_executed_run_to_portal({"id": "priv-deploy", "title": "Private Deploy Run", "steps": []}, api_base=base)
        assert run_saved["created"] is True

        assert all(item["auth"] == f"Bearer {fake_bearer}" for item in captured)
    finally:
        srv.shutdown()


def test_runner_and_cli_resolve_private_user_registry_by_id_or_url(tmp_path: Path, monkeypatch) -> None:
    from cotutorial.cli import main as cli_main
    from cotutorial.runner import plan_tutorial, run_tutorial

    fake_bearer = "pa_" + "at_test_runner_123456"
    cred_file = tmp_path / "creds.json"
    cred_file.write_text(json.dumps({"access_token": fake_bearer, "email": "u@example.com"}), encoding="utf-8")
    monkeypatch.setenv("COTUTORIAL_CREDENTIALS_PATH", str(cred_file))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    tut_payload = {
        "schema": "cotutorial.plan/v1",
        "id": "my-priv-flow",
        "title": "My Private Flow",
        "summary": "Verify and open portal URL",
        "visibility": "private",
        "steps": [
            {"id": "step-check", "title": "Check host", "command": "cotutorial doctor --json"},
            {"id": "step-open", "title": "Approve URL", "command": "open 'https://tellmesh.com/login/connect.html?portal=user-oqllm-com'"},
        ],
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.headers.get("Authorization") == f"Bearer {fake_bearer}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path.startswith("/v1/user/tutorials/my-priv-flow"):
                self.wfile.write(json.dumps(tut_payload).encode("utf-8"))
            else:
                self.wfile.write(json.dumps({"tutorials": [tut_payload]}).encode("utf-8"))

        def log_message(self, format, *args):
            return

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        monkeypatch.setenv("COTUTORIAL_API_BASE", base)
        monkeypatch.setenv("COTUTORIAL_RUNS_DIR", str(tmp_path / "runs"))

        tut, waves = plan_tutorial("my-priv-flow")
        assert tut.id == "my-priv-flow" and len(waves) == 2

        tut_u, run_u = run_tutorial(f"{base}/v1/user/tutorials/my-priv-flow", dry_run=True, yes=False)
        assert tut_u.id == "my-priv-flow"
        assert run_u.overall_status == "ready"

        assert cli_main(["registry", "list", "--api-base", base]) == 0
        assert cli_main(
            [
                "registry",
                "run",
                "my-priv-flow",
                "--executor",
                "uribus",
                "--dry-run",
                "--uribus-log",
                str(tmp_path / "registry.uribus.jsonl"),
            ]
        ) == 2
        assert cli_main(["run", "https://user.cotutorial.com/?tab=registry&template=my-priv-flow#registry", "--yes"]) == 2
    finally:
        srv.shutdown()
