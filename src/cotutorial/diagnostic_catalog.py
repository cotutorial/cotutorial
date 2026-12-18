"""A read catalog admitted by the host for one CoTutorial session."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cotutorial.catalog_preview import ReadCatalog


MAX_READ_CHOICES = 8  # ApiFit refuses a larger choice.


@dataclass(frozen=True)
class DiagnosticCatalog:
    """Supply authority and validated route inputs from the trusted host.

    Operations map allowed identifiers to trusted descriptions. The reader
    binds both catalog requests to the same authenticated session.
    """

    read: ReadCatalog
    operations: Mapping[str, str]
    arguments: dict[str, Any]


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.casefold()) if len(word) > 2}


def narrow_choices(query: str, choices: Mapping[str, str]) -> dict[str, str]:
    """Keep the choices that share most words with the query, in catalog order on a tie."""
    if len(choices) <= MAX_READ_CHOICES:
        return dict(choices)
    wanted = _words(query)
    ranked = sorted(choices, key=lambda identity: -len(wanted & _words(choices[identity])))
    return {identity: choices[identity] for identity in ranked[:MAX_READ_CHOICES]}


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
            # ``eligible`` follows the snapshot; the host's own order decides ties.
            admitted = {identity: label for identity, label in labels.items() if identity in eligible}
            return choose_read_operation(safe_query, narrow_choices(safe_query, admitted))
        except Incompatible as exc:
            if exc.code == "uncertain_decision":
                return None
            raise

    return plan_catalog_operation(
        read=catalog.read, choose=choose, allowed_ids=labels.keys(), arguments=catalog.arguments,
    )
