"""Plan a diagnostic read against the caller's current URTLog catalog."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Set
from typing import Any

ReadCatalog = Callable[[str, dict[str, str]], dict[str, Any]]
ChooseOperation = Callable[[tuple[str, ...]], str | None]


class CatalogPreviewError(ValueError):
    """The catalog selection could not be turned into a verified preview."""


def _read(read: ReadCatalog, endpoint: str, query: dict[str, str]) -> dict[str, Any]:
    try:
        response = read(endpoint, query)
    except (OSError, ValueError):
        raise CatalogPreviewError("catalog_read_failed") from None
    if not isinstance(response, dict):
        raise CatalogPreviewError("invalid_catalog_response")
    return response


def _confirm(read: ReadCatalog, snapshot: dict, operation: dict) -> None:
    confirmed = _read(read, "/v1/poa/preview", {
        "uri": operation["uri"],
        "operation_id": operation["id"],
        "catalog_digest": snapshot["catalogDigest"],
    })
    if (
        confirmed.get("schema") != "urtlog.apifit-operation-preview/v1"
        or confirmed.get("executed") is not False
        or confirmed.get("executionAllowed") is not False
        or confirmed.get("operation") != operation
        or any(confirmed.get(key) != snapshot[key] for key in ("catalogDigest", "revision", "expiresAt"))
    ):
        raise CatalogPreviewError("preview_changed")


def plan_catalog_operation(
    *,
    read: ReadCatalog,
    choose: ChooseOperation,
    allowed_ids: Set[str],
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Build a preview using an authenticated, read-only URTLog adapter.

    The caller computes allowed_ids from its goal, session and active adapters.
    The chooser can select one of those IDs or return None. Neither the chooser
    nor the returned plan controls the adapter, the arguments or execution.
    """
    try:
        from apifit import Incompatible, catalog, fit
        from apifit.uribus import CATALOG_SCHEMA, catalog_snapshot
    except ImportError:
        raise CatalogPreviewError("apifit_unavailable") from None

    snapshot = _read(read, "/v1/poa/registry", {"view": "apifit"})
    if snapshot.get("schema") != CATALOG_SCHEMA:
        raise CatalogPreviewError("invalid_catalog_response")
    try:
        eligible = tuple(op.name for op in catalog(snapshot) if op.name in allowed_ids)
    except Incompatible as exc:
        raise CatalogPreviewError(str(exc)) from None
    if not eligible:
        raise CatalogPreviewError("no_allowed_operation")

    try:
        selected = choose(eligible)
    except (OSError, ValueError):
        raise CatalogPreviewError("chooser_unavailable") from None
    if selected is None:
        raise CatalogPreviewError("chooser_refused")
    if not isinstance(selected, str) or selected not in eligible:
        raise CatalogPreviewError("choice_not_allowed")

    try:
        fitted = fit(snapshot, snapshot, selected, arguments, via="uribus")
        operation = next(row for row in snapshot["operations"] if row["id"] == selected)
        _confirm(read, snapshot, operation)
        catalog_snapshot(snapshot)
    except Incompatible as exc:
        raise CatalogPreviewError(str(exc)) from None

    plan = {
        "schema": "cotutorial.catalog-preview/v1",
        "operationId": selected,
        "request": fitted["request"],
        "observation": fitted["targetObservation"],
        "executed": False,
        "executionAllowed": False,
    }
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {**plan, "planDigest": "sha256:" + hashlib.sha256(encoded).hexdigest()}
