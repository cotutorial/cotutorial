"""Tests for cotutorial.task_router (delegating to twinerd-tui when present + stdlib fallback)."""

from __future__ import annotations

from cotutorial.models import Tutorial, TutorialStep
from cotutorial.task_router import route_tutorial, route_tutorial_step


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
