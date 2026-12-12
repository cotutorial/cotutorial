"""Session start of the cotutorial test suite: fail once, with the fix, when the native kernel is missing.

Tests import cotutorial from ``src/`` (``pythonpath`` in ``pyproject.toml``), so an installed wheel
does not help here: the Rust kernel has to be built in this checkout. Without it, every test that
touched the kernel failed with its own ``NativeArtifactError`` traceback, and none of them said what
to do. This guard ends the session once, naming the cause and the way out.
"""
from __future__ import annotations

import pytest

# Needed by tests/test_kernel_guard.py. Allowed here because this is the suite's top-level conftest.
pytest_plugins = ["pytester"]

KERNEL_MISSING = """

cotutorial's native kernel is not usable in this checkout: {problem}

Tests import cotutorial from src/ (pythonpath in pyproject.toml), so an installed wheel does not help.
The Rust kernel has to be built in this checkout:

    cargo build --release --locked        # run in crates/cotutorial-kernel

Then run the suite through the enrolled runtime:

    wellman run --root <this checkout> -- python -m pytest -q

`wellman run` refuses a checkout that has no .venv of its own (GOV-EXECUTION-001). For the tests a
venv with pytest installed is enough; Python 3.13 and the sorust wheel are only needed to build a
release wheel.
"""


def _kernel_problem() -> str | None:
    """Return why the kernel cannot be used, or None when it can."""
    try:
        from cotutorial import verify_native_artifacts

        verify_native_artifacts()
    except Exception as exc:  # NativeArtifactError, ImportError, OSError: all mean "not usable here"
        return f"{type(exc).__name__}: {exc}"
    return None


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    # trylast: after the governance plugin's own session start, so a change set that is not
    # deliverable is reported before the environment it would run in.
    if getattr(session.config.option, "collectonly", False):
        return
    problem = _kernel_problem()
    if problem is not None:
        # Printed here, once. `pytest.exit(msg)` would make pytest echo the message a second time
        # on stderr ("Exit: ...") next to its own summary line on stdout.
        print(KERNEL_MISSING.format(problem=problem), flush=True)
        pytest.exit(returncode=1)