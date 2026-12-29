"""A read catalog admitted by the host for one CoTutorial session."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cotutorial.catalog_preview import ReadCatalog

MAX_READ_CHOICES = 8  # ApiFit refuses a larger choice.
_QUALIFIED_URI_RE = re.compile(
    r"(?:[A-Za-z0-9][A-Za-z0-9._/-]*:)?(?:proc://|urn:)[A-Za-z0-9./:~_-]+",
    re.IGNORECASE,
)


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
    return {word for word in re.findall(r"[^\W_]+", text.casefold()) if len(word) > 2}


def _explicit_uri_tokens(query: str) -> tuple[str, ...]:
    return tuple(token.rstrip(".:") for token in _QUALIFIED_URI_RE.findall(query))


def _identity_uri(identity: str) -> str:
    lowered = identity.casefold()
    for scheme in ("proc://", "urn:"):
        idx = lowered.find(scheme)
        if idx >= 0:
            return identity[idx:]
    return ""


def _matches_explicit_token(identity: str, token: str) -> bool:
    if token.casefold().startswith(("proc://", "urn:")):
        return _identity_uri(identity) == token
    return identity == token


def _rank_key(wanted: set[str], identity: str, label: str) -> tuple[int, int, int, int]:
    header = label.split(" — ", 1)[0]
    service_prefix = header.split(": ", 1)[0] if ": " in header else ""
    return (
        -len(wanted & _words(header)),
        -len(wanted & _words(service_prefix)),
        -len(wanted & _words(identity)),
        -len(wanted & _words(label)),
    )


def narrow_choices(query: str, choices: Mapping[str, str]) -> dict[str, str]:
    """Keep exact URI matches or highest-ranked choices, in catalog order on a tie."""
    explicit_tokens = _explicit_uri_tokens(query)
    if explicit_tokens:
        exact = [
            identity
            for identity in choices
            if any(_matches_explicit_token(identity, token) for token in explicit_tokens)
        ]
        return {identity: choices[identity] for identity in exact[:MAX_READ_CHOICES]}
    wanted = _words(query)
    ranked = sorted(choices, key=lambda identity: _rank_key(wanted, identity, choices[identity]))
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
            narrowed = narrow_choices(safe_query, admitted)
            if not narrowed:
                return None
            return choose_read_operation(safe_query, narrowed)
        except Incompatible as exc:
            if exc.code == "uncertain_decision":
                return None
            raise

    return plan_catalog_operation(
        read=catalog.read, choose=choose, allowed_ids=labels.keys(), arguments=catalog.arguments,
    )
