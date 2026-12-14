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
