"""Parse visible Google rows. A receipt is evidence, never another posted payment."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import date
from decimal import Decimal

MONTHS = (
    "jan sty",
    "feb lut",
    "mar",
    "apr kwi",
    "may maj",
    "jun cze",
    "jul lip",
    "aug sie",
    "sep wrz",
    "oct paź",
    "nov lis",
    "dec gru",
)
MONTH = {k: i for i, words in enumerate(MONTHS, 1) for k in words.split()}
DATE = re.compile(
    r"\b(?:(?P<iso>20\d\d-\d\d-\d\d)|(?P<day>\d{1,2})[./](?P<mon>\d{1,2})[./](?P<year>20\d\d)"
    r"|(?P<before>\d{1,2})\s+(?P<word>[^\W\d_]+)\.?,?\s+(?P<y>20\d\d)"
    r"|(?P<en>[^\W\d_]+)\.?\s+(?P<after>\d{1,2}),?\s+(?P<yr>20\d\d))(?=\b|T\d\d:)",
    re.IGNORECASE,
)
CURRENCY = r"(?:PLN|zł|US\$|USD|EUR|GBP|CZK|CHF|€|\$|£)"
NUMBER = r"(?:\d{1,3}(?:[., ]\d{3})+|\d+)(?:[.,]\d{1,2})?"
AMOUNT = re.compile(
    rf"(?<![\w.,])([+−-]?)\s*(?:({CURRENCY})\s*([+−-]?{NUMBER})|({NUMBER})\s*({CURRENCY}))(?!\w)",
    re.IGNORECASE,
)
ORDER = re.compile(r"\bGPA\.\d{4}-\d{4}-\d{4}-\d{5}(?:\.\.\d+)?\b")
MASK_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){9,15}(\d{4})(?!\d)")
MAIL = re.compile(r"[\w.+-]+@[\w.-]+")
CODE = re.compile(
    r"\b(?:otp|security code|verification code|kod weryfikacyjny|hasło|password)\b",
    re.IGNORECASE,
)
FIELDS = (
    "key",
    "source",
    "kind",
    "date",
    "amount",
    "currency",
    "description",
    "review",
)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def read_date(text: str) -> date | None:
    for m in DATE.finditer(text):
        try:
            if m["iso"]:
                return date.fromisoformat(m["iso"])
            if m["day"]:
                return date(int(m["year"]), int(m["mon"]), int(m["day"]))
            month = MONTH[(m["word"] or m["en"])[:3].lower()]
            return date(int(m["y"] or m["yr"]), month, int(m["before"] or m["after"]))
        except (ValueError, KeyError):
            continue
    return None


def read_amount(text: str) -> tuple[str, str] | None:
    values = set()
    text = DATE.sub(lambda m: " " if read_date(m[0]) else m[0], text)
    for m in AMOUNT.finditer(text.replace("\xa0", " ").replace("\u202f", " ")):
        raw = (m[3] or m[4]).replace(" ", "").replace("−", "-")
        curr = (m[2] or m[5]).upper()
        curr = {"$": "USD", "US$": "USD", "ZŁ": "PLN", "€": "EUR", "£": "GBP"}.get(
            curr, curr
        )
        cents = re.search(r"[.,](\d{1,2})$", raw)
        number = re.sub(r"[.,]", "", raw[: cents.start()] if cents else raw)
        total = Decimal(number + ("." + cents[1] if cents else ""))
        if m[1] in ("−", "-"):
            total = -abs(total)
        values.add((format(total, ".2f"), curr))
    return next(iter(values)) if len(values) == 1 else None


def parse_row(raw: dict, source: str, year: int, account: str) -> dict | None:
    """None means out of scope. An unverifiable transaction must not pass silently."""
    text = " ".join(raw.get("text", "").split())
    if not text or CODE.search(text):
        raise ValueError("unreadable")
    dt = read_date(raw.get("date", ""))
    if source != "gmail" and not dt:
        dt = read_date(text)
    catalog = source in ("subscriptions", "methods")
    if not catalog and dt and dt.year != year:
        return None
    if not catalog and not dt:
        raise ValueError("missing_date")
    money = None if catalog else read_amount(text)
    kind = {
        "gmail": "receipt_candidate",
        "subscriptions": "subscription",
        "methods": "payment_method",
    }.get(source, "transaction")
    if kind == "transaction":
        if not money:
            raise ValueError("ambiguous_amount")
        if re.search(r"refund|zwrot|zwrócono", text, re.IGNORECASE):
            kind = "refund"
        elif re.search(
            r"failed|declined|anulowan|odrzucon|pending|oczekuj|cancelled",
            text,
            re.IGNORECASE,
        ):
            kind = "unconfirmed"
    stable = raw.get("id", "").strip()
    if source == "gmail" and not stable:
        raise ValueError("missing_message_id")
    order = ORDER.search(text)
    if source == "gmail":
        text = raw.get("subject", "Receipt candidate")
    label = MASK_CARD.sub(r"•••• \1", MAIL.sub("[email]", text))
    label = re.sub(r"https?://\S+", "[link]", label)
    label = re.sub(r"\b\d{6,}\b", "[number]", label)
    if source == "methods":
        dt = None
        label = re.sub(r"\b\d{1,2}\s*/\s*\d{2,4}\b", "[expiry]", label)
    if source == "gmail":
        label = re.sub(r"[^\s]{32,}", "[ref]", label)
    ref = digest("|".join((account, source, stable or str(dt) + "|" + text)))
    return {
        "key": ref,
        "source": source,
        "kind": kind,
        "date": dt.isoformat() if dt else "",
        "amount": money[0] if money else "",
        "currency": money[1] if money else "",
        "description": label[:240],
        "review": "" if stable else "no_source_id",
        "_order": digest(order[0]) if order else "",
        "_stable": bool(stable),
    }


def reconcile(records: list[dict]) -> list[dict]:
    """Keep distinct agreements; flag a repeated reference across views for review."""
    refs = Counter(r["_order"] for r in records if r["_order"])
    values = Counter(
        (r["date"], r["amount"], r["currency"]) for r in records if r["amount"]
    )
    output = []
    for item in records:
        row = {k: item[k] for k in FIELDS}
        if item["_order"] and refs[item["_order"]] > 1:
            row["review"] = "shared_order"
        elif (
            item["amount"]
            and values[item["date"], item["amount"], item["currency"]] > 1
        ):
            row["review"] = "same_amount_and_date"
        output.append(row)
    return output
