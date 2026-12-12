"""A missing kernel is reported with the way out that tests actually need (ticket-093)."""

from __future__ import annotations

import cotutorial
import pytest


def test_missing_kernel_message_names_the_in_tree_build(monkeypatch: pytest.MonkeyPatch) -> None:
    if (cotutorial._PACKAGE_DIR / "sorust-artifacts.json").exists():
        pytest.skip("wheel mode: the kernel ships inside the wheel")

    # A source checkout with no kernel in tree is the dead end every test used to hit.
    monkeypatch.setattr(cotutorial, "_find_source_rust_so", lambda: None)
    with pytest.raises(cotutorial.NativeArtifactError) as caught:
        cotutorial.verify_native_artifacts()

    message = str(caught.value)
    assert "`cargo build --release --locked` in crates/cotutorial-kernel" in message
    assert "from src/" in message