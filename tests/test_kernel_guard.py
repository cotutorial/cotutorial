"""Without the native kernel a test session stops once and names the fix (ticket-093)."""

from __future__ import annotations

from pathlib import Path

GUARD = Path(__file__).with_name("conftest.py")

BROKEN = """
class NativeArtifactError(RuntimeError):
    pass


def verify_native_artifacts():
    raise NativeArtifactError("No sorust-artifacts.json or compiled libcotutorial_kernel.so found.")
"""
HEALTHY = """
def verify_native_artifacts():
    return {"mode": "source-dev"}
"""
CAUSE = "No sorust-artifacts.json or compiled libcotutorial_kernel.so found."
FIX = "cargo build --release --locked"


def _project(pytester, stub: str) -> None:
    """The real guard, byte for byte, against a stub package: the session needs no kernel."""
    # The enrolled runtime keeps pytest's basetemp inside the checkout, so this directory lies under
    # the repository. Left alone, pytest would find the repository's pyproject.toml upwards and load
    # its addopts (the governance plugin), which is not importable from here. Own ini, own rootdir.
    pytester.makeini("[pytest]\n")
    pytester.makeconftest(GUARD.read_text(encoding="utf-8"))
    (pytester.mkpydir("cotutorial") / "__init__.py").write_text(stub, encoding="utf-8")
    pytester.makepyfile(test_ok="def test_ok():\n    pass\n")


def test_session_without_the_kernel_stops_once_and_names_the_fix(pytester) -> None:
    _project(pytester, BROKEN)
    result = pytester.runpytest_subprocess()

    out = result.stdout.str()
    everything = out + result.stderr.str()
    assert result.ret != 0
    assert CAUSE in everything  # the original cause is kept, not replaced
    assert FIX in out and "crates/cotutorial-kernel" in out
    assert "wellman run --root <this checkout> -- python -m pytest -q" in out
    # Said once across both streams: pytest echoes an exit message on stderr as well.
    assert everything.count(CAUSE) == 1
    assert everything.count("wellman run --root <this checkout>") == 1
    assert "Traceback" not in everything
    assert "1 passed" not in out  # and nothing was reported as run


def test_session_with_the_kernel_runs_normally(pytester) -> None:
    _project(pytester, HEALTHY)
    result = pytester.runpytest_subprocess()

    result.assert_outcomes(passed=1)
    assert "native kernel" not in result.stdout.str()


def test_collect_only_does_not_need_the_kernel(pytester) -> None:
    _project(pytester, BROKEN)
    result = pytester.runpytest_subprocess("--collect-only", "-q")

    assert result.ret == 0
    assert "test_ok" in result.stdout.str()