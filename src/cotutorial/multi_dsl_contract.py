"""Read-only Multi-DSL typed contract validation and deterministic evaluation (Atlas r6.39 O01 B2-B4).

Reuses `cotutorial.evidence` JSON comparison helpers. Zero network, shell, or Docker execution.
Markdown inputs are strictly classified as documents (`executionGranted: False`).
"""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from typing import Any

from .evidence import _comparison_value

PRODUCT_CONTRACT_SCHEMA = "cotutorial.multi-dsl.product-list/v1"
RESULT_CONTRACT_SCHEMA = "cotutorial.multi-dsl.product-totals/v1"
KNOWN_FIELD_TYPES = frozenset({"string", "integer", "boolean"})
REQUIRED_PRODUCT_FIELDS = ("sku", "quantity", "unitPriceGrosze", "unit", "currency")
OPTIONAL_PRODUCT_FIELDS = ("active",)
ALLOWED_PRODUCT_FIELDS = frozenset(REQUIRED_PRODUCT_FIELDS) | frozenset(OPTIONAL_PRODUCT_FIELDS)
ALLOWED_FILTER_FIELDS = frozenset({"sku", "quantity", "unitPriceGrosze", "active", "unit", "currency"})
ALLOWED_OPS = ("==", "!=", ">=", "<=", ">", "<")

_SKU_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_OQL_SELECT_RE = re.compile(
    r"^SELECT\s+sku\s*,\s*quantity\s*,\s*unitPriceGrosze\s+WHERE\s+(.+?)(?:\s+ORDER\s+BY\s+sku\s+(ASC|DESC))?\s*$",
    re.IGNORECASE,
)
_PRED_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9_]*)\s*(==|!=|>=|<=|>|<)\s*(.+)$"
)
_POLICY_NAME_RE = re.compile(r"^POLICY\s+([A-Za-z0-9._-]+)\s*$")
_POLICY_SUM_RE = re.compile(
    r"^SUM\s+quantity\s*\*\s*unitPriceGrosze\s+AS\s+totalGrosze\s*$",
    re.IGNORECASE,
)
_YAML_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CANON_INT_RE = re.compile(r"-?(?:0|[1-9][0-9]*)")
_CANON_FLOAT_RE = re.compile(r"-?(?:0|[1-9][0-9]*)\.[0-9]+")
_LITERAL_STR_RE = re.compile(r'"[^"]*"|\'[^\']*\'')
_FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n.*?```", re.DOTALL)
_FORBIDDEN_DSL_KEYWORDS = frozenset({
    "DELETE", "UPDATE", "INSERT", "DROP", "ALTER", "EXEC", "EXECUTE",
    "RUN", "DEPLOY", "GRANT", "SHELL", "RM", "CHMOD", "CURL", "WGET",
})
_ORDER_KEYWORDS = frozenset({"ASC", "DESC"})


class ContractError(ValueError):
    """Fail-closed contract or DSL error with a stable machine-readable code."""

    def __init__(self, code: str, where: str = "", *, status: str = "REJECTED") -> None:
        self.code = code
        self.where = where
        self.status = status
        super().__init__(f"{code} {where}".strip())


def canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Encode a dict as canonical UTF-8 JSON, rejecting NaN/Infinity."""
    if not isinstance(payload, dict):
        raise ContractError("object_required", "payload")
    try:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ContractError("invalid_json_value", "payload") from exc


def payload_digest(payload: dict[str, Any]) -> str:
    """Return a deterministic sha256 digest of a canonical JSON object."""
    return "sha256:" + hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def classify_field_presence(record: dict[str, Any], field: str) -> str:
    """Distinguish absent key (`MISSING`), explicit `null` (`NULL`), and value (`PRESENT`)."""
    if field not in record:
        return "MISSING"
    if record[field] is None:
        return "NULL"
    return "PRESENT"


def validate_declared_type(type_name: Any) -> dict[str, Any]:
    """Classify a declared schema type without silently coercing unknown types."""
    if isinstance(type_name, str) and type_name in KNOWN_FIELD_TYPES:
        return {"status": "KNOWN", "type": type_name}
    return {"status": "UNKNOWN", "type": type_name, "reason": "unknown_type"}


def _require_strict_int(value: Any, where: str, *, allow_zero: bool = True) -> int:
    if type(value) is bool:
        raise ContractError("boolean_vs_number", where, status="MISMATCH")
    if type(value) is not int:
        raise ContractError("integer_required", where, status="MISMATCH")
    if value < 0 or (not allow_zero and value == 0):
        raise ContractError("invalid_integer_range", where, status="MISMATCH")
    return value


def _strict_equal(left: Any, right: Any, path: str) -> None:
    if type(left) is not type(right):
        raise ContractError("lossy_roundtrip", path, status="MISMATCH")
    if isinstance(left, dict):
        if left.keys() != right.keys():
            raise ContractError("lossy_roundtrip", path, status="MISMATCH")
        for key in left:
            _strict_equal(left[key], right[key], f"{path}/{key}")
    elif isinstance(left, list):
        if len(left) != len(right):
            raise ContractError("lossy_roundtrip", path, status="MISMATCH")
        for idx, (a, b) in enumerate(zip(left, right)):
            _strict_equal(a, b, f"{path}/{idx}")
    elif left != right:
        raise ContractError("lossy_roundtrip", path, status="MISMATCH")


def verify_lossless_roundtrip(original: dict[str, Any], roundtripped: dict[str, Any]) -> dict[str, Any]:
    """Verify exact type- and key-preserving equality across serialization round-trips."""
    if not isinstance(original, dict) or not isinstance(roundtripped, dict):
        raise ContractError("lossy_roundtrip", "root", status="MISMATCH")
    _strict_equal(original, roundtripped, "root")
    if _comparison_value(original) != _comparison_value(roundtripped):
        raise ContractError("lossy_roundtrip", "root", status="MISMATCH")
    return {"status": "MATCH", "digest": payload_digest(original)}


def validate_product_document(doc: Any) -> dict[str, Any]:
    """Validate a fictional product-list contract document fail-closed."""
    if not isinstance(doc, dict):
        raise ContractError("object_required", "document")
    if doc.get("schema") != PRODUCT_CONTRACT_SCHEMA:
        raise ContractError("version_conflict", "schema", status="MISMATCH")
    extra_top = set(doc.keys()) - {"schema", "items"}
    if extra_top:
        raise ContractError("unknown_field", min(extra_top))
    items = doc.get("items")
    if not isinstance(items, list) or not items:
        raise ContractError("missing_items", "items")

    normalized_items: list[dict[str, Any]] = []
    seen_skus: set[str] = set()
    for idx, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise ContractError("object_required", f"items/{idx}")
        extra = set(raw.keys()) - ALLOWED_PRODUCT_FIELDS
        if extra:
            raise ContractError("unknown_field", f"items/{idx}/{min(extra)}")
        for req_field in REQUIRED_PRODUCT_FIELDS:
            presence = classify_field_presence(raw, req_field)
            if presence == "MISSING":
                raise ContractError("missing_required_field", f"items/{idx}/{req_field}")
            if presence == "NULL":
                raise ContractError("null_not_allowed", f"items/{idx}/{req_field}")

        sku = raw["sku"]
        if not isinstance(sku, str) or not _SKU_RE.fullmatch(sku):
            raise ContractError("invalid_sku", f"items/{idx}/sku")
        if sku in seen_skus:
            raise ContractError("duplicate_sku", f"items/{idx}/sku")
        seen_skus.add(sku)

        quantity = _require_strict_int(raw["quantity"], f"items/{idx}/quantity", allow_zero=False)
        unit_price = _require_strict_int(
            raw["unitPriceGrosze"], f"items/{idx}/unitPriceGrosze", allow_zero=True
        )
        if raw["unit"] != "grosze":
            raise ContractError("unit_mismatch", f"items/{idx}/unit", status="MISMATCH")
        if raw["currency"] != "PLN":
            raise ContractError("currency_mismatch", f"items/{idx}/currency", status="MISMATCH")
        active_presence = classify_field_presence(raw, "active")
        if active_presence == "NULL":
            raise ContractError("null_not_allowed", f"items/{idx}/active")
        if active_presence == "PRESENT" and type(raw["active"]) is not bool:
            raise ContractError("boolean_required", f"items/{idx}/active", status="MISMATCH")
        active = True if active_presence == "MISSING" else raw["active"]
        normalized_items.append({
            "sku": sku, "quantity": quantity, "unitPriceGrosze": unit_price,
            "unit": "grosze", "currency": "PLN", "active": active,
        })

    normalized = {"schema": PRODUCT_CONTRACT_SCHEMA, "items": normalized_items}
    return {**normalized, "inputDigest": payload_digest(normalized)}


def _no_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ContractError("duplicate_key", key, status="MISMATCH")
        obj[key] = value
    return obj


def _reject_non_finite_json(raw: str) -> Any:
    try:
        return json.loads(raw, parse_float=Decimal, object_pairs_hook=_no_duplicate_pairs)
    except ContractError:
        raise
    except (TypeError, ValueError) as exc:
        raise ContractError("invalid_json", "input") from exc


def load_products_json(text: str) -> dict[str, Any]:
    """Load, validate, and verify lossless round-trip of a JSON product list."""
    parsed = _reject_non_finite_json(text)
    if not isinstance(parsed, dict):
        raise ContractError("object_required", "json")
    validated = validate_product_document(parsed)
    canonical = json.loads(json.dumps(parsed, sort_keys=True, allow_nan=False))
    verify_lossless_roundtrip(parsed, canonical)
    return validated


_YAML_BOOL_MAP = {"true": True, "yes": True, "on": True, "false": False, "no": False, "off": False}


def _parse_yaml_scalar_subset(raw: str) -> Any:
    """Parse one YAML scalar with strict canonical base-10 integer grammar."""
    token = raw.strip()
    if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
        try:
            decoded = json.loads(token)
        except ValueError as exc:
            raise ContractError("invalid_yaml", "bad_string") from exc
        if not isinstance(decoded, str):
            raise ContractError("invalid_yaml", "bad_string")
        return decoded
    if len(token) >= 2 and token[0] == "'" and token[-1] == "'":
        return token[1:-1].replace("''", "'")
    if token == "[]":
        return []
    lower = token.lower()
    if lower in ("", "null", "~"):
        return None
    if lower in _YAML_BOOL_MAP:
        return _YAML_BOOL_MAP[lower]
    if _CANON_INT_RE.fullmatch(token):
        return int(token)
    return float(token) if _CANON_FLOAT_RE.fullmatch(token) else token


def _split_yaml_kv(text: str) -> tuple[str, str]:
    if ":" not in text:
        raise ContractError("invalid_yaml", "missing_colon")
    key, value = (part.strip() for part in text.split(":", 1))
    if not _YAML_KEY_RE.fullmatch(key):
        raise ContractError("invalid_yaml", "invalid_key")
    return key, value


def _parse_products_yaml_subset(text: str) -> dict[str, Any]:
    """Single deterministic YAML parser for product-list documents (indent 0 or 2 lists)."""
    if not isinstance(text, str):
        raise ContractError("invalid_yaml", "input")
    doc: dict[str, Any] = {}
    items: list[dict[str, Any]] | None = None
    list_indent: int | None = None
    item_indent: int | None = None
    for raw_line in text.splitlines():
        if "\t" in raw_line:
            raise ContractError("invalid_yaml", "tab_indent")
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if items is not None and stripped.startswith("- "):
            if list_indent is not None and indent != list_indent:
                raise ContractError("invalid_yaml", "bad_indent")
            list_indent, item_indent = indent, indent + 2
            key, val = _split_yaml_kv(stripped[2:].strip())
            items.append({key: _parse_yaml_scalar_subset(val)})
        elif items and item_indent is not None and indent == item_indent:
            key, val = _split_yaml_kv(stripped)
            if key in items[-1]:
                raise ContractError("duplicate_key", key, status="MISMATCH")
            items[-1][key] = _parse_yaml_scalar_subset(val)
        elif indent == 0:
            items = list_indent = item_indent = None
            key, val = _split_yaml_kv(stripped)
            if key in doc:
                raise ContractError("duplicate_key", key, status="MISMATCH")
            if key == "items" and val == "":
                items = doc["items"] = []
            else:
                doc[key] = _parse_yaml_scalar_subset(val)
        else:
            raise ContractError("invalid_yaml", "bad_indent")
    if not doc:
        raise ContractError("invalid_yaml", "empty")
    return doc


def load_products_yaml(text: str) -> dict[str, Any]:
    """Load, validate, and verify lossless round-trip of a YAML product list identically everywhere."""
    parsed = _parse_products_yaml_subset(text)
    validated = validate_product_document(parsed)
    json_rt = json.loads(json.dumps(parsed, sort_keys=True, allow_nan=False))
    verify_lossless_roundtrip(parsed, json_rt)
    return validated


def _parse_literal(raw: str, where: str) -> str | int | bool:
    token = raw.strip()
    if token.lower() == "true":
        return True
    if token.lower() == "false":
        return False
    if _CANON_INT_RE.fullmatch(token):
        return int(token)
    if _LITERAL_STR_RE.fullmatch(token):
        return token[1:-1]
    raise ContractError("invalid_literal", where)


def _field_type(field: str) -> str:
    return "integer" if field in ("quantity", "unitPriceGrosze") else ("boolean" if field == "active" else "string")


def _matches_predicate(item: dict[str, Any], pred: dict[str, Any]) -> bool:
    left, right, op = item[pred["field"]], pred["value"], pred["op"]
    ops = {
        "==": lambda a, b: type(a) is type(b) and a == b,
        "!=": lambda a, b: not (type(a) is type(b) and a == b),
        ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b, "<": lambda a, b: a < b,
    }
    if op not in ops:
        raise ContractError("unsupported_operator", op)
    return ops[op](left, right)


def _parse_predicate(expr: str, code: str) -> dict[str, Any]:
    match = _PRED_RE.fullmatch(expr.strip())
    if not match:
        raise ContractError(code, expr.strip())
    field, op, raw_lit = match.groups()
    if field not in ALLOWED_FILTER_FIELDS:
        raise ContractError(code, f"field:{field}")
    value = _parse_literal(raw_lit, f"literal:{field}")
    expected_type = _field_type(field)
    if expected_type == "integer" and type(value) is not int:
        raise ContractError("boolean_vs_number" if type(value) is bool else code, f"type:{field}")
    if expected_type == "boolean" and type(value) is not bool:
        raise ContractError(code, f"type:{field}")
    if expected_type == "string" and type(value) is not str:
        raise ContractError(code, f"type:{field}")
    if expected_type in ("boolean", "string") and op not in ("==", "!="):
        raise ContractError(code, f"op:{op}")
    return {"field": field, "op": op, "value": value}


def parse_oql_query(query: str) -> dict[str, Any]:
    """Parse the restricted read-only OQL SELECT/WHERE/ORDER BY subset."""
    if not isinstance(query, str) or not query.strip():
        raise ContractError("unsupported_oql_semantics", "empty")
    upper_tokens = set(re.findall(r"[A-Za-z_]+", query.upper()))
    forbidden = upper_tokens & _FORBIDDEN_DSL_KEYWORDS
    if forbidden:
        raise ContractError("unsupported_oql_semantics", min(forbidden))
    if " OR " in f" {query.upper()} " or "(" in query or ")" in query or ";" in query:
        raise ContractError("unsupported_oql_semantics", "compound_or_subquery")
    match = _OQL_SELECT_RE.fullmatch(query.strip())
    if not match:
        raise ContractError("unsupported_oql_semantics", "syntax")
    where_clause, order = match.groups()
    parts = re.split(r"\s+AND\s+", where_clause.strip(), flags=re.IGNORECASE)
    predicates = [_parse_predicate(part, "unsupported_oql_semantics") for part in parts if part.strip()]
    if not predicates:
        raise ContractError("unsupported_oql_semantics", "where")
    order_norm = (order or "ASC").upper()
    if order_norm not in _ORDER_KEYWORDS:
        raise ContractError("unsupported_oql_semantics", f"order:{order_norm}")
    return {"predicates": predicates, "order": order_norm}


def parse_policy_dsl(policy_text: str) -> dict[str, Any]:
    """Parse the restricted read-only Policy DSL (POLICY / REQUIRE / FILTER / SUM)."""
    if not isinstance(policy_text, str) or not policy_text.strip():
        raise ContractError("unsupported_policy_dsl_semantics", "empty")
    name: str | None = None
    requirements: list[dict[str, Any]] = []
    predicates: list[dict[str, Any]] = []
    has_sum = False
    for raw_line in policy_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        first_word = line.split(None, 1)[0].upper()
        if first_word in _FORBIDDEN_DSL_KEYWORDS:
            raise ContractError("unsupported_policy_dsl_semantics", first_word)
        name_match = _POLICY_NAME_RE.fullmatch(line)
        if name_match:
            if name is not None:
                raise ContractError("unsupported_policy_dsl_semantics", "duplicate_policy")
            name = name_match.group(1)
            continue
        if first_word == "REQUIRE":
            pred = _parse_predicate(line[len("REQUIRE"):], "unsupported_policy_dsl_semantics")
            if pred["op"] != "==":
                raise ContractError("unsupported_policy_dsl_semantics", "require_op")
            requirements.append(pred)
            continue
        if first_word == "FILTER":
            predicates.append(_parse_predicate(line[len("FILTER"):], "unsupported_policy_dsl_semantics"))
            continue
        if _POLICY_SUM_RE.fullmatch(line):
            if has_sum:
                raise ContractError("unsupported_policy_dsl_semantics", "duplicate_sum")
            has_sum = True
            continue
        raise ContractError("unsupported_policy_dsl_semantics", first_word)
    if name is None or not has_sum:
        raise ContractError("unsupported_policy_dsl_semantics", "incomplete_policy")
    return {"name": name, "requirements": requirements, "predicates": predicates, "order": "ASC"}


def _validate_predicate(pred: Any) -> dict[str, Any]:
    if not isinstance(pred, dict):
        raise ContractError("unsupported_filter", "predicate")
    field, op, val = pred.get("field"), pred.get("op"), pred.get("value")
    if field not in ALLOWED_FILTER_FIELDS or op not in ALLOWED_OPS:
        raise ContractError("unsupported_filter", str(field))
    expected = _field_type(field)
    ok = (expected == "integer" and type(val) is int) or (expected == "boolean" and type(val) is bool) or (expected == "string" and type(val) is str)
    if not ok or (expected in ("boolean", "string") and op not in ("==", "!=")):
        raise ContractError("unsupported_filter", str(field))
    return pred


def evaluate_products(
    doc: dict[str, Any],
    *,
    predicates: list[dict[str, Any]] | None = None,
    requirements: list[dict[str, Any]] | None = None,
    order: str = "ASC",
) -> dict[str, Any]:
    """Deterministically validate, filter, and total products in exact integer grosze."""
    if not isinstance(order, str) or order.upper() not in _ORDER_KEYWORDS:
        raise ContractError("unsupported_order", str(order))
    if isinstance(doc, dict) and "inputDigest" in doc and set(doc) <= {"schema", "items", "inputDigest"}:
        validated = validate_product_document({"schema": doc.get("schema"), "items": doc.get("items")})
        if not isinstance(doc["inputDigest"], str) or doc["inputDigest"] != validated["inputDigest"]:
            raise ContractError("digest_mismatch", "inputDigest", status="MISMATCH")
    else:
        validated = validate_product_document(doc)
    checked_reqs = [_validate_predicate(req) for req in (requirements or [])]
    checked_preds = [_validate_predicate(pred) for pred in (predicates or [])]
    items = validated["items"]
    for req in checked_reqs:
        for item in items:
            if not _matches_predicate(item, req):
                raise ContractError(
                    "policy_requirement_failed", f"{item['sku']}/{req['field']}", status="MISMATCH"
                )
    matched = [item for item in items if all(_matches_predicate(item, p) for p in checked_preds)]
    matched.sort(key=lambda row: row["sku"], reverse=(order.upper() == "DESC"))
    total_qty = sum(item["quantity"] for item in matched)
    total_grosze = sum(item["quantity"] * item["unitPriceGrosze"] for item in matched)
    result_core = {
        "schema": RESULT_CONTRACT_SCHEMA, "unit": "grosze", "currency": "PLN",
        "itemCount": len(matched), "totalQuantity": total_qty, "totalGrosze": total_grosze,
        "matchedSkus": [item["sku"] for item in matched], "items": matched, "executionAuthority": False,
    }
    return {**result_core, "outputDigest": payload_digest(result_core)}


def evaluate_oql(doc: dict[str, Any], query: str) -> dict[str, Any]:
    """Evaluate a restricted read-only OQL query against a validated product document."""
    parsed = parse_oql_query(query)
    return evaluate_products(doc, predicates=parsed["predicates"], order=parsed["order"])


def evaluate_policy_dsl(doc: dict[str, Any], policy_text: str) -> dict[str, Any]:
    """Evaluate a restricted read-only Policy DSL document against a validated product document."""
    parsed = parse_policy_dsl(policy_text)
    return evaluate_products(doc, predicates=parsed["predicates"], requirements=parsed["requirements"], order=parsed["order"])


def inspect_markdown_document(markdown_text: str) -> dict[str, Any]:
    """Classify Markdown strictly as a non-executable document, never an execution grant."""
    if not isinstance(markdown_text, str):
        raise ContractError("string_required", "markdown")
    blocks = _FENCED_BLOCK_RE.findall(markdown_text)
    return {
        "classification": "DOCUMENT_ONLY",
        "executionGranted": False,
        "codeBlockCount": len(blocks),
        "reason": "markdown_is_document_not_execution_grant",
    }
