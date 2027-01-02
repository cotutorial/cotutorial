"""A failed read is a result, not a pending task with satisfied prerequisites."""
import pytest

from cotutorial._compiled import reduce_run_state, render_terminal_view


def machine(name, *deps):
    return {"id": name, "actor": "machine", "kind": "read", "depends_on": list(deps)}


def test_failure_does_not_make_a_probe_or_its_consumer_ready():
    plan = {"steps": [machine("observe"), machine("consume", "observe")]}
    results = {"observe": {"status": "failed", "message": "Probe refused."}}
    state = reduce_run_state(plan, results)
    assert state["overall_status"] == "blocked"
    assert state["ready_machine"] == []
    assert state["failed_steps"] == ["observe"]
    report = render_terminal_view(plan, results)
    assert "[blocked]" in report
    assert "Probe refused." in report


def test_independent_machine_step_is_still_available_after_failure():
    plan = {"steps": [machine("observe"), machine("other")]}
    state = reduce_run_state(plan, {"observe": {"status": "failed"}})
    assert state["ready_machine"] == ["other"]
    assert state["overall_status"] == "ready"


@pytest.mark.parametrize("status", ["passed", "completed", "skipped"])
def test_a_successful_retry_unlocks_the_consumer(status):
    plan = {"steps": [machine("observe"), machine("consume", "observe")]}
    state = reduce_run_state(plan, {"observe": {"status": status}})
    assert state["ready_machine"] == ["consume"]
    assert state["failed_steps"] == []


@pytest.mark.parametrize("actor", [None, "", "machine", "human"])
def test_failed_step_uses_the_same_actor_default_as_pending_work(actor):
    plan = {"steps": [{"id": "observe", "actor": actor}]}
    state = reduce_run_state(plan, {"observe": {"status": "failed"}})
    assert state["ready_machine"] == []
    assert state["awaiting_human"] == (["observe"] if actor == "human" else [])
    assert state["failed_steps"] == ["observe"]
