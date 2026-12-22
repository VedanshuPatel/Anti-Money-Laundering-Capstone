"""Check document readings against the text actually supplied to the model."""

import re
from datetime import date

from aml_agent.contracts import DocReading, Stated
from aml_agent.contracts.documents import account_key


def contains_account(text: str, account: str) -> bool:
    """Allow formatting differences in an account while keeping the original text for quote checks."""
    key = account_key(account)
    if not key:
        return False
    pattern = r"[ -]*".join(re.escape(char) for char in key)
    return any(
        contains_identifier(text, match.group()) for match in re.finditer(rf"(?<![\w-]){pattern}(?![\w-])", text)
    )


def contains_identifier(text: str, value: str) -> bool:
    """Match the complete identifier, preserving its spaces and hyphens."""
    if not value.strip() or re.search(r"[*•]|[Xx]{3,}\d", value):
        return False
    for match in re.finditer(rf"(?<![\w-]){re.escape(value)}(?![\w-])", text):
        prefix = text[: match.start()]
        if re.search(r"(?:\bending(?: in)?|X{3,})\s*$", prefix, re.IGNORECASE):
            continue
        if value.isdigit() and prefix.endswith(("*", "•")):
            continue
        return True
    return False


def has_quote(quote: str | None, text: str) -> bool:
    """Apply the minimum quote length and exact slice requirements."""
    return quote is not None and len(quote.strip()) >= 15 and quote in text


def _date_in_quote(value: date, quote: str) -> bool:
    # OP-22: accept a numeric day/month pair only when its order is unambiguous.
    if re.search(rf"\b{value.isoformat()}\b", quote):
        return True
    day, month, year = value.day, value.month, value.year
    names = "January February March April May June July August September October November December"
    name = names.split()[month - 1]
    month_text = rf"(?:{name}|{name[:3]}\.?)"
    written = rf"\b(?:0?{day} {month_text}|{month_text} 0?{day},?) {year}\b"
    if re.search(written, quote, re.IGNORECASE):
        return True
    if day <= 12 and day != month:
        return False
    return any(re.search(rf"\b0?{a}([./-])0?{b}\1(?:{year})\b", quote) for a, b in ((day, month), (month, day)))


def check_reading(reading: DocReading, text: str) -> DocReading:
    """Keep supported values and clear both halves of an unsupported fact."""
    fields = reading.model_dump()
    for name in DocReading.model_fields:
        fact = getattr(reading, name)
        if not isinstance(fact, Stated) or fact.value is None:
            continue
        if (
            not has_quote(fact.quote, text)
            or (isinstance(fact.value, date) and not _date_in_quote(fact.value, fact.quote or ""))
            or (
                name in {"invoice_amount", "invoice_currency"} and not contains_identifier(fact.quote or "", fact.value)
            )
        ):
            fields[name] = {"value": None, "quote": None}
    confirmer = reading.confirmed_by
    if confirmer.value is not None and not contains_identifier(confirmer.quote or "", confirmer.value):
        fields["confirmed_by"] = {"value": None, "quote": None}
    for name in ("account_numbers", "invoice_numbers"):
        fields[name] = [
            item
            for item in fields[name]
            if has_quote(item["quote"], text)
            and contains_identifier(item["quote"], item["value"])
            and contains_identifier(text, item["value"])
        ]
    return DocReading.model_validate(fields)
