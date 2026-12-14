"""Tests for cotutorial.task_router (delegating to twinerd-tui when present + stdlib fallback)."""

from __future__ import annotations

from cotutorial import cli as cotutorial_cli
from cotutorial.models import Tutorial, TutorialStep
from cotutorial.task_router import resolve_router_env, route_tutorial, route_tutorial_step, select_tutorial_executor


def _sample_tutorial() -> Tutorial:
    return Tutorial(
        id="route-demo",
        title="Hybrid Demo",
        summary="Route web, portal, CAPTCHA, and shell steps",
        steps=[
            TutorialStep(
                id="s1-health",
                title="Check /healthz API",
                actor="machine",
                kind="read",
                description="curl https://digitname.com/healthz",
                actions=[{"cmd": "curl -fsS https://digitname.com/healthz"}],
            ),
            TutorialStep(
                id="s2-portal-form",
                title="Fill logged-in portal JDG form with Lockerless password",
                actor="machine",
                kind="write",
                description="logged-in portal session form for https://digitname.com/ using nip and password",
                actions=[{"cmd": "twinerd-action-b64 eyJhY3Rpb24iOiJmaWxsIn0"}],
            ),
            TutorialStep(
                id="s3-captcha",
                title="Complete Turnstile CAPTCHA check",
                actor="human",
                kind="manual",
                description="Wait for human completion of captcha on https://digitname.com/login",
            ),
        ],
    )


def test_route_tutorial_step_enforces_human_gate_on_captcha_and_2fa() -> None:
    for desc in (
        "Login with Cloudflare Turnstile captcha",
        "Submit TOTP 2FA verification code",
    ):
        for use_tui in (True, False):
            dec = route_tutorial_step(
                {"step_id": "gate", "description": desc, "url": "https://portal.example.org/login"},
                env="logged-in-cdp-tab",
                use_twinerd_tui=use_tui,
            )
            assert dec["selected_adapter"] == "human_gate"
            assert dec["executor"] == "human_gate"
            assert dec["human_gate_required"] is True


def test_route_tutorial_dag_and_secret_isolation_with_and_without_twinerd_tui() -> None:
    tut = _sample_tutorial()
    for use_tui in (True, False):
        routed = route_tutorial(tut, env="logged-in-cdp-tab", use_twinerd_tui=use_tui)
        assert routed["schema"] == "cotutorial.task-route/v1"
        assert routed["step_count"] == 3
        assert routed["human_gate_count"] == 1
        by_id = {d["step_id"]: d for d in routed["decisions"]}
        assert by_id["s1-health"]["executor"] == "shell"
        assert by_id["s2-portal-form"]["selected_adapter"] == "cotutorial_scoped_tab"
        assert by_id["s2-portal-form"]["executor"] == "twinerd"
        assert by_id["s3-captcha"]["executor"] == "human_gate"


def test_resolve_router_env_and_cli_route_and_auto_executor(capsys) -> None:
    import json

    assert resolve_router_env("local", tab_url="https://digitname.com/") == "logged-in-cdp-tab"
    assert resolve_router_env("docker") == "docker-novnc"
    assert resolve_router_env("ssh") == "remote-ssh-sudo"
    assert resolve_router_env("headless-ci") == "headless-ci"

    sel = select_tutorial_executor(_sample_tutorial(), env="logged-in-cdp-tab")
    assert sel["recommended_executor"] == "twinerd"
    assert sel["human_gate_steps"] == ["s3-captcha"]

    assert cotutorial_cli.main(["route", "github-app-install-lockerless", "--env", "headless-ci", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tutorial_id"] == "github-app-install-lockerless"
    assert payload["recommended_executor"] in {"shell", "standard"}

    assert cotutorial_cli.main(["route", "github-app-install-lockerless", "--env", "headless-ci", "--no-twinerd-tui", "--json"]) == 0
    fallback_payload = json.loads(capsys.readouterr().out)
    assert fallback_payload["router_backend"] == "cotutorial-stdlib-fallback"

    rc = cotutorial_cli.main(["run", "github-app-install-lockerless", "--executor", "auto", "--dry-run", "--json"])
    run_out = json.loads(capsys.readouterr().out)
    assert run_out["tutorial"]["id"] == "github-app-install-lockerless"
    assert run_out["run"]["schema"] == "cotutorial.run/v1"
    if rc == 1:
        step_results = run_out["run"].get("step_results") or {}
        assert any(isinstance(v, dict) and v.get("needs_human") for v in step_results.values())
    else:
        assert rc in (0, 2)


def test_run_tutorial_auto_dispatches_mixed_shell_twinerd_surface_and_human_gate(tmp_path) -> None:
    import json
    from cotutorial import runner
    from cotutorial.twinerd_executor import BoundTabSession, TabScopeConfig, encode_twinerd_action_command

    tut_path = tmp_path / "mixed-auto.json"
    tw_cmd = encode_twinerd_action_command({"action": "assert_text", "selector": "body", "contains": "OK"})
    tut_payload = {
        "schema": "cotutorial.tutorial/v1",
        "id": "mixed-auto-dispatch",
        "title": "Mixed auto dispatch",
        "summary": "Mix shell, surface, twinerd, and human_gate steps under executor=auto",
        "steps": [
            {
                "id": "s1-shell",
                "title": "Run shell echo",
                "actor": "machine",
                "kind": "write",
                "description": "echo shell-ok",
                "actions": [{"cmd": "echo shell-ok"}],
            },
            {
                "id": "s2-surface",
                "title": "Render ASCII HTML preview",
                "actor": "machine",
                "kind": "write",
                "depends_on": ["s1-shell"],
                "description": "render ascii html preview",
                "actions": [{"cmd": 'tui-action {"action":"pty_run","argv":["echo","surface-ok"],"expect_text":"surface-ok"}'}],
            },
            {
                "id": "s3-twinerd",
                "title": "Submit logged-in portal form",
                "actor": "machine",
                "kind": "write",
                "depends_on": ["s2-surface"],
                "description": "logged-in portal session form for https://digitname.com/ using password",
                "actions": [{"cmd": tw_cmd}],
            },
            {
                "id": "s4-captcha",
                "title": "Complete Cloudflare Turnstile captcha",
                "actor": "machine",
                "kind": "write",
                "depends_on": ["s3-twinerd"],
                "description": "Complete Cloudflare Turnstile captcha on https://digitname.com/login",
                "actions": [{"cmd": "echo should-not-run"}],
            },
            {
                "id": "s5-after-captcha",
                "title": "Post gate step",
                "actor": "machine",
                "kind": "write",
                "depends_on": ["s4-captcha"],
                "description": "echo after-gate",
                "actions": [{"cmd": "echo after-gate"}],
            },
        ],
    }
    tut_path.write_text(json.dumps(tut_payload), encoding="utf-8")

    surface_calls: list[list[str]] = []
    cdp_calls: list[tuple[str, dict]] = []

    def _fake_surface_runner(argv, timeout):
        surface_calls.append(list(argv))
        return 0, "surface-ok", ""

    def _fake_cdp_runner(ws_url, act, **kwargs):
        cdp_calls.append((ws_url, dict(act)))
        return {"action": act["action"], "status": "passed", "result": {"matched": True}}

    session = BoundTabSession(
        scope=TabScopeConfig(bound_url="https://digitname.com/", bound_host="digitname.com", vm="default", connector="twinerd"),
        display=":99",
        novnc_url="http://127.0.0.1:6080/vnc.html",
        cdp_port=9222,
        target_id="tab-1",
        ws_url="ws://127.0.0.1:9222/devtools/page/1",
    )

    _, run = runner.run_tutorial(
        str(tut_path),
        yes=True,
        executor="auto",
        env="logged-in-cdp-tab",
        allowed_commands=("echo shell-ok", "echo after-gate"),
        twinerd_session=session,
        cdp_runner=_fake_cdp_runner,
        surface_runner=_fake_surface_runner,
    )

    assert run.overall_status == "awaiting_human"
    assert run.step_results["s1-shell"]["status"] == "passed"
    assert run.step_results["s1-shell"]["executor"] == "shell"
    assert run.step_results["s2-surface"]["status"] == "passed"
    assert run.step_results["s2-surface"]["executor"] == "surface"
    assert "surface-ok" in run.step_results["s2-surface"]["actions"][0]["screen_text"]
    assert run.step_results["s3-twinerd"]["status"] == "passed"
    assert run.step_results["s3-twinerd"]["executor"] == "twinerd"
    assert len(cdp_calls) == 1
    assert run.step_results["s4-captcha"]["status"] == "awaiting_human"
    assert run.step_results["s4-captcha"]["executor"] == "human_gate"
    assert run.step_results["s4-captcha"]["human_gate_required"] is True
    assert run.step_results["s4-captcha"]["needs_human"] is True
    assert "s5-after-captcha" not in run.step_results


def test_run_tutorial_auto_shell_only_does_not_bind_twinerd_session(tmp_path, monkeypatch) -> None:
    import json
    from cotutorial import runner, twinerd_executor

    def _forbid_bind(**kwargs):
        raise AssertionError("bind_scoped_tab_session must not be called for shell-only auto tutorial")

    monkeypatch.setattr(twinerd_executor, "bind_scoped_tab_session", _forbid_bind)

    tut_path = tmp_path / "shell-only-auto.json"
    tut_payload = {
        "schema": "cotutorial.tutorial/v1",
        "id": "shell-only-auto",
        "title": "Shell only auto",
        "summary": "Pure shell command tutorial",
        "steps": [
            {
                "id": "s1-shell",
                "title": "Run local echo",
                "actor": "machine",
                "kind": "write",
                "description": "echo local-only",
                "actions": [{"cmd": "echo local-only"}],
            }
        ],
    }
    tut_path.write_text(json.dumps(tut_payload), encoding="utf-8")

    _, run = runner.run_tutorial(
        str(tut_path),
        yes=True,
        executor="auto",
        env="headless-ci",
        allowed_commands=("echo local-only",),
    )

    assert run.overall_status == "completed"
    assert run.step_results["s1-shell"]["status"] == "passed"
    assert run.step_results["s1-shell"]["executor"] == "shell"


def test_run_tutorial_auto_surface_failure_blocks_auto_human_continuation(tmp_path) -> None:
    import json
    from cotutorial import runner

    tut_path = tmp_path / "auto-surface-fail.json"
    tut_payload = {
        "schema": "cotutorial.tutorial/v1",
        "id": "auto-surface-fail",
        "title": "Surface failure parity in auto",
        "summary": "Verify surface failure halts mark_human_done cascade in auto mode",
        "steps": [
            {
                "id": "s1-surface-fail",
                "title": "Render ASCII HTML preview",
                "actor": "machine",
                "kind": "write",
                "description": "render ascii html preview",
                "actions": [{"cmd": 'tui-action {"action":"pty_run","argv":["false"],"expect_text":"ok"}'}],
            },
            {
                "id": "s2-human",
                "title": "Confirm step",
                "actor": "human",
                "kind": "manual",
                "depends_on": ["s1-surface-fail"],
                "description": "Confirm previous step succeeded",
            },
        ],
    }
    tut_path.write_text(json.dumps(tut_payload), encoding="utf-8")

    def _failing_surface_runner(argv, timeout):
        return 1, "", "boom"

    _, run = runner.run_tutorial(
        str(tut_path),
        yes=True,
        mark_human_done=True,
        executor="auto",
        env="headless-ci",
        surface_runner=_failing_surface_runner,
    )

    assert run.step_results["s1-surface-fail"]["executor"] == "surface"
    assert run.step_results["s1-surface-fail"]["status"] == "failed"
    assert (run.step_results.get("s2-human") or {}).get("status") != "completed"
    assert run.overall_status != "completed"


def test_cli_auto_executor_routes_tutorial_only_once(tmp_path, monkeypatch, capsys) -> None:
    import json
    from cotutorial import task_router

    tut_path = tmp_path / "single-route.json"
    tut_payload = {
        "schema": "cotutorial.tutorial/v1",
        "id": "single-route-auto",
        "title": "Single route verification",
        "summary": "Verify CLI --executor auto reuses routed_plan instead of double-routing",
        "steps": [
            {
                "id": "s1-shell",
                "title": "Echo once",
                "actor": "machine",
                "kind": "write",
                "description": "echo once",
                "actions": [{"cmd": "echo once"}],
            }
        ],
    }
    tut_path.write_text(json.dumps(tut_payload), encoding="utf-8")

    orig_route = task_router.route_tutorial
    calls = 0

    def _counting_route(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig_route(*args, **kwargs)

    monkeypatch.setattr(task_router, "route_tutorial", _counting_route)

    rc = cotutorial_cli.main(["run", str(tut_path), "--executor", "auto", "--yes", "--cmd", "echo once", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["tutorial"]["id"] == "single-route-auto"
    assert out["run"]["overall_status"] == "completed"
    assert calls == 1
