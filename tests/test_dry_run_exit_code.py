from cotutorial.cli import _run_exit_code


def test_completed_run_exits_zero():
    assert _run_exit_code("completed") == 0
    assert _run_exit_code("completed", dry_run=True) == 0


def test_ready_dry_run_preflight_exits_zero():
    assert _run_exit_code("ready", dry_run=True) == 0


def test_ready_real_run_is_still_incomplete():
    assert _run_exit_code("ready") == 1


def test_awaiting_human_exits_two_in_both_modes():
    assert _run_exit_code("awaiting_human") == 2
    assert _run_exit_code("awaiting_human", dry_run=True) == 2


def test_blocked_dry_run_still_fails():
    assert _run_exit_code("blocked", dry_run=True) == 1
    assert _run_exit_code("blocked") == 1
