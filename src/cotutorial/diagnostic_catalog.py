"""A read catalog admitted by the host for one CoTutorial session."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cotutorial.catalog_preview import ReadCatalog


@dataclass(frozen=True)
class DiagnosticCatalog:
    """Supply authority and validated route inputs from the trusted host.

    Operations map allowed identifiers to trusted descriptions. The reader
    binds both catalog requests to the same authenticated session.
    """

    read: ReadCatalog
    operations: Mapping[str, str]
    arguments: dict[str, Any]


def preview_diagnostic(catalog: DiagnosticCatalog, safe_query: str) -> dict[str, Any]:
    """Select a read operation with local D1 and verify the resulting preview."""
    from cotutorial.catalog_preview import CatalogPreviewError, plan_catalog_operation

    try:
        from apifit import Incompatible
        from apifit.read_choice import choose_read_operation
    except ImportError:
        raise CatalogPreviewError("apifit_unavailable") from None

    labels = dict(catalog.operations)
    if not labels:
        raise CatalogPreviewError("no_allowed_operation")

    def choose(eligible: tuple[str, ...]) -> str | None:
        try:
            return choose_read_operation(safe_query, {identity: labels[identity] for identity in eligible})
        except Incompatible as exc:
            if exc.code == "uncertain_decision":
                return None
            raise

    return plan_catalog_operation(
        read=catalog.read, choose=choose, allowed_ids=labels.keys(), arguments=catalog.arguments,
    )
