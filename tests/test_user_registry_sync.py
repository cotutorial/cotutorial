import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from cotutorial.portal_sync import list_user_registry_tutorials, save_executed_run_to_portal, save_user_registry_tutorial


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
