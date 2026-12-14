# Agent Notes — ticket-150 (antigravity)

- **Authorization**: `SESSION_EXECUTION_AUTHORIZATION`
- **Ticket**: `ticket-150`
- **Issue**: `cotutorial/cotutorial#152` (`PLF-008`)
- **Worktree**: `.worktrees/ticket-150--support-per-step-mixed-executor-dispatch-for-executor-auto-in-runner`

## Changes
1. Updated `src/cotutorial/runner.py` so `run_tutorial(..., executor="auto")` evaluates `route_tutorial` once, derives `step_route_map` and `has_twinerd_steps`, and dispatches each mutating step through its routed executor (`shell`, `twinerd`, `surface`, or fail-closed `human_gate`).
2. Updated `src/cotutorial/cli.py` so `run` and `registry run` pass `executor="auto"` into `run_tutorial` instead of collapsing multi-executor tutorials to a single uniform executor.
3. Added mixed-executor regression tests to `tests/test_task_router.py`.
