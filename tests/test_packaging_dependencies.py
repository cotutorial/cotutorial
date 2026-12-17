"""Dependency metadata names the published uribus package, its extras and docs."""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _project() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def test_required_dependencies_use_the_published_package_names():
    dependencies = _project()["dependencies"]
    assert dependencies == ["uribus>=0.1.0", "uritime-urtlog>=0.4.3"]
    assert not any("uritime-uribus" in item or "git+" in item for item in dependencies)


def test_optional_catalog_and_tui_extras_stay_optional():
    extras = _project()["optional-dependencies"]
    assert extras["apifit"] == ["apifit>=0.4.1"]
    assert extras["tui"] == ["twinerd-tui>=0.1.0"]
    assert set(extras) >= {"test", "dns", "tui", "apifit"}


def test_docs_name_the_published_packages():
    query_doc = (ROOT / "docs" / "query.md").read_text(encoding="utf-8")
    dev_doc = (ROOT / "docs" / "DEVELOPMENT.md").read_text(encoding="utf-8")
    assert "uritime-uribus" not in query_doc
    assert "`uribus` is a required cotutorial dependency" in query_doc
    assert "uribus>=0.1.0" in dev_doc
    assert "apifit>=0.4.1" in dev_doc


def test_missing_backend_diagnostic_names_uribus_without_checkout_fallback(tmp_path, monkeypatch):
    import cotutorial.query as query_module

    monkeypatch.delenv("COTUTORIAL_URIBUS_SRC", raising=False)
    for name in ("uribus", "uribus.query", "uribus.records", "uribus.tui"):
        monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setattr(query_module, "__file__", str(tmp_path / "isolated" / "cotutorial" / "query.py"))
    with pytest.raises(query_module.QueryBackendUnavailable) as excinfo:
        query_module._import_backend()
    message = str(excinfo.value)
    assert "uribus package" in message
    assert "uritime-uribus" not in message
