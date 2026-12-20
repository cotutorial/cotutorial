"""Routing for website-login and Plesk deployment requests before generic scoring."""

import pytest

from cotutorial.ask import plan
from cotutorial.decision import decide_action_uri


@pytest.mark.parametrize("query", [
    "zaloguj się na stronę i sprawdź konto",
    "zaloguj się do panelu przez twinerd z lockerless",
    "login to the customer portal and check the account",
])
def test_site_login_asks_for_target_instead_of_personauth(query):
    result = decide_action_uri(query, use_remote=False)
    assert result["state"] == "clarify"
    assert result["reason"] == "login_target_required"
    assert result["selected_uri"] == ""
    assert result["execution_allowed"] is False
    assert "Lockerless" in result["clarification"]
    assert "twinerd-lockerless-site-login" in result["clarification"]
    preview = plan(query)
    assert preview["state"] == "clarify"
    assert preview["selected_uri"] == ""
    assert preview["execution_allowed"] is False


def test_device_login_still_routes_to_personauth_device_start():
    result = decide_action_uri("zaloguj urzadzenie", use_remote=False)
    assert result["selected_uri"] == "proc://cotutorial/auth/device/start"
    preview = plan("zaloguj urzadzenie")
    assert preview["state"] == "plan"
    assert preview["selected_uri"] == "proc://cotutorial/auth/device/start"
    assert preview["execution_allowed"] is False


@pytest.mark.parametrize("query", [
    "wdroż stronę na plesk",
    "deploy the application to Plesk",
])
def test_plesk_deploy_explains_missing_connector(query):
    result = decide_action_uri(query, use_remote=False)
    assert result["state"] == "clarify"
    assert result["reason"] == "plesk_deploy_not_wired"
    assert result["selected_uri"] == ""
    assert result["execution_allowed"] is False
    assert "urirun-connector-plesk" in result["clarification"]


@pytest.mark.parametrize("query", [
    "obróć klucz API Plesk i zapisz w lockerless",
    "rotate the Plesk REST API key and store it in Lockerless",
])
def test_plesk_key_rotation_points_to_the_scenario(query):
    result = decide_action_uri(query, use_remote=False)
    assert result["state"] == "clarify"
    assert result["reason"] == "plesk_key_rotation_template"
    assert result["selected_uri"] == ""
    assert result["execution_allowed"] is False
    assert "plesk-rotate-api-key-to-lockerless" in result["clarification"]


@pytest.mark.parametrize("query", [
    "utwórz subdomenę w panelu plesk i wygeneruj certyfikat letsencrypt",
    "create a subdomain in Plesk and issue a Let's Encrypt certificate",
])
def test_plesk_subdomain_and_letsencrypt_points_to_the_scenario(query):
    result = decide_action_uri(query, use_remote=False)
    assert result["state"] == "clarify"
    assert result["reason"] == "plesk_subdomain_letsencrypt_template"
    assert result["selected_uri"] == ""
    assert result["execution_allowed"] is False
    assert "plesk-subdomain-letsencrypt" in result["clarification"]
    assert "cotutorial.plesk_panel" in result["clarification"]


@pytest.mark.parametrize("query", [
    "wykonaj zadanie koru",
    "run the next koru queue task",
])
def test_koru_tasks_are_not_claimed_as_cotutorial_execution(query):
    result = decide_action_uri(query, use_remote=False)
    assert result["state"] == "clarify"
    assert result["reason"] == "koru_task_not_wired"
    assert result["selected_uri"] == ""
    assert result["execution_allowed"] is False
    assert "koru --queue --project" in result["clarification"]
