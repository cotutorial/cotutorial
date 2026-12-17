import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest

from cotutorial.oqllm_bridge import OqllmGenerationError, _chat_completion_json, generate_tutorial


ENVELOPE = "proc_call proc://device/test/llm/chat/v1 ok rc=0 receipt=rcpt_test | {\"ok\": true}"


def completion(content):
    return {"choices": [{"message": {"content": content}}]}


@contextmanager
def provider(responses):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            status, payload = responses.pop(0) if responses else (200, completion(ENVELOPE))
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield "http://127.0.0.1:%d" % server.server_port, requests
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_envelope_is_stripped_and_receipt_recorded():
    with provider([]) as (base, requests):
        receipts = []
        result = _chat_completion_json("sys", "usr", base_url=base, auth_key="key",
                                       json_schema={"type": "object"}, receipt_sink=receipts)
        assert result == {"ok": True}
        assert receipts == ["rcpt_test"]
        assert requests[0]["messages"][1]["content"] == "usr"
        assert requests[0]["forward_messages"] is True
        assert requests[0]["max_tokens"] == 262144


def test_timeout_resumes_with_command_id():
    responses = [
        (504, {"error": "tellmesh_timeout", "message": "waiting", "command_id": "cmd_test", "retry_after_s": 0}),
        (200, completion(ENVELOPE)),
    ]
    with provider(responses) as (base, requests):
        result = _chat_completion_json("sys", "usr", base_url=base, auth_key="key",
                                       json_schema={"type": "object"}, max_resumes=2)
        assert result == {"ok": True}
        assert requests[1]["command_id"] == "cmd_test"


def test_device_error_is_structured():
    responses = [(502, {"error": "tellmesh_device_error", "message": "device failed",
                        "device_id": "dev", "command_id": "cmd", "detail": "timeout"})]
    with provider(responses) as (base, _):
        with pytest.raises(OqllmGenerationError) as error:
            _chat_completion_json("sys", "usr", base_url=base, auth_key="key",
                                  json_schema={"type": "object"})
        assert error.value.details["http"] == 502
        assert error.value.details["device_id"] == "dev"
        assert error.value.details["command_id"] == "cmd"


def test_non_json_content_is_rejected_without_leaking_it():
    with provider([(200, completion("proc_call proc://device/test/llm/chat/v1 ok rc=0 receipt=r | not-json"))]) as (base, _):
        with pytest.raises(OqllmGenerationError) as error:
            _chat_completion_json("sys", "usr", base_url=base, auth_key="key")
        assert "content_sha256" in error.value.details
        assert "not-json" not in str(error.value)


def test_require_llm_fails_closed():
    with patch("cotutorial.oqllm_bridge._chat_completion_json",
               side_effect=OqllmGenerationError("boom", details={"device_id": "dev"})):
        with pytest.raises(OqllmGenerationError):
            generate_tutorial("zzz unrelated wording qqq", use_llm=True, api_key="key", require_llm=True)


def test_fallback_warns_instead_of_silent_success(capsys):
    with patch("cotutorial.oqllm_bridge._chat_completion_json",
               side_effect=OqllmGenerationError("boom", details={"device_id": "dev"})):
        tutorial = generate_tutorial("zzz unrelated wording qqq", use_llm=True, api_key="key")
    assert tutorial.generator == "deterministic-fallback"
    assert "OQLLM generation unavailable" in capsys.readouterr().err


def test_require_llm_without_key():
    with patch("cotutorial.oqllm_bridge.resolve_oqllm_token", return_value=None):
        with pytest.raises(OqllmGenerationError):
            generate_tutorial("zzz unrelated wording qqq", use_llm=True, require_llm=True)


def test_fenced_json_is_extracted():
    with provider([(200, completion("```json\n{\"ok\": true}\n```"))]) as (base, _):
        assert _chat_completion_json("sys", "usr", base_url=base, auth_key="key") == {"ok": True}


def test_json_object_mode_omits_schema():
    import os
    with provider([]) as (base, requests):
        with __import__("unittest.mock", fromlist=["patch"]).patch.dict(os.environ, {"OQLLM_JSON_SCHEMA": "0"}):
            _chat_completion_json("sys", "usr", base_url=base, auth_key="key", json_schema={"type": "object"})
        assert requests[0]["response_format"] == {"type": "json_object"}


def test_generate_refuses_low_confidence_template_match():
    problem = (
        "provision a GitHub credential from the Lockerless vault into a systemd service "
        "(write GH_TOKEN into the service credentials file, restart, verify)"
    )
    tutorial = generate_tutorial(problem, use_llm=False)
    assert tutorial.generator == "deterministic-fallback"
    assert tutorial.id == "custom-operational-triage"
    assert "No built-in template matched" in tutorial.summary


def test_generate_keeps_confident_template_match():
    tutorial = generate_tutorial("clone browser chrome --vm dev-onboarding", use_llm=False)
    assert tutorial.generator.startswith("template-matched(")
    assert tutorial.id != "custom-operational-triage"
