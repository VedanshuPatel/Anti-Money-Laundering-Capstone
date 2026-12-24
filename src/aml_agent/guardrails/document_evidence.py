"""Check document readings against the text actually supplied to the model."""

import re
from datetime import date
from enum import Enum

from aml_agent.contracts import AuthorityResult, DocReading, RecordParty, Stated
from aml_agent.contracts.documents import account_key
from aml_agent.guardrails.policy_evidence import restore_quote


def named_role(party: Stated[RecordParty]) -> RecordParty | None:
    """Only carry a role into prose if the passage names it. The reviewer still checks the attribution."""
    if party.quote and party.value in re.findall(r"\w+", party.quote.casefold()):
        return party.value
    return None


def contains_account(text: str, account: str) -> bool:
    """Allow formatting differences in an account while keeping the original text for quote checks."""
    key = account_key(account)
    if not key:
        return False
    pattern = r"[ -]*".join(re.escape(char) for char in key)
    for match in re.finditer(rf"(?<![\w-]){pattern}(?![\w-])", text):
        if key[0].isdigit() and re.search(r"\d +$", text[: match.start()]):
            continue
        if key[-1].isdigit() and re.match(r" +\d", text[match.end() :]):
            continue
        if _unmasked(text[: match.start()], match.group()):
            return True
    return False


def _unmasked(prefix: str, value: str) -> bool:
    if re.search(r"[*•]|[Xx]{3,}\d", value) or re.search(r"(?:\bending(?: in)?|X{3,})\s*$", prefix, re.IGNORECASE):
        return False
    return not (account_key(value).isdigit() and prefix.endswith(("*", "•")))


def contains_identifier(text: str, value: str) -> bool:
    """Match the complete identifier, preserving its spaces and hyphens."""
    if not value.strip():
        return False
    matches = re.finditer(rf"(?<![\w-]){re.escape(value)}(?![\w-])", text)
    return any(_unmasked(text[: match.start()], value) for match in matches)


def has_quote(quote: str | None, text: str) -> bool:
    """Apply the minimum quote length and exact slice requirements."""
    return quote is not None and len(quote.strip()) >= 15 and quote in text


def _source_fragment(quote: str | None, text: str) -> str:
    if not quote or not quote.strip():
        return ""
    return quote if quote in text else restore_quote(quote, text, require_unique=True) or ""


def _with_context(fragment: str, text: str) -> str:
    """Expand a short, unique fragment within its sentence or line only."""
    if not fragment or has_quote(fragment, text) or text.find(fragment) != text.rfind(fragment):
        return fragment
    sentences = re.split(r"(?<=[.!?])\s+|[\r\n]+", text)
    return next((sentence.strip() for sentence in sentences if fragment in sentence), fragment)


def _date_in_quote(value: date, quote: str) -> bool:
    # OP-22: accept a numeric day/month pair only when its order is unambiguous.
    if re.search(rf"\b{value.isoformat()}\b", quote):
        return True
    day, month, year = value.day, value.month, value.year
    names = "January February March April May June July August September October November December"
    name = names.split()[month - 1]
    month_text = rf"(?:{name}|{name[:3]}\.?)"
    suffix = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    day_text = rf"0?{day}(?:{suffix})?"
    written = rf"\b(?:{day_text}\s+{month_text}|{month_text}\s+{day_text}),?\s+{year}\b"
    if re.search(written, quote, re.IGNORECASE):
        return True
    if day <= 12 and day != month:
        return False
    return any(re.search(rf"\b0?{a}([./-])0?{b}\1(?:{year})\b", quote) for a, b in ((day, month), (month, day)))


_VALIDITY_DATE = re.compile(
    r"\b(?:(?:valid|recorded|approved|authority|authori[sz]ation|confirmation|appointment|coverage)"
    r"\s+(?:(?:from|starting)\s+[\d./-]+\s+)?(?:from|starting|through|until|to)"
    r"|effective(?:\s+from)?|expires?(?:\s+on)?)"
    r"\s*:?\s*(?P<literal>(?P<first>\d{1,2})(?P<sep>[./-])(?P<second>\d{1,2})(?P=sep)\d{4})\b",
    re.IGNORECASE,
)


def _ambiguous_validity(text: str) -> Stated[str] | None:
    """Preserve an uncertain boundary even when both ISO fields were correctly left unstated."""
    for match in _VALIDITY_DATE.finditer(text):
        a, b = int(match["first"]), int(match["second"])
        if 1 <= a <= 12 and 1 <= b <= 12 and a != b:
            quote = text[max(0, match.start() - 15) : match.end()]
            return Stated[str](value=match["literal"], quote=quote)
    return None


def _amount_in_quote(amount: str, currency: str | None, quote: str) -> bool:
    unit = re.escape(currency or "")
    return bool(re.search(rf"(?<![\w.,])(?:{unit})?{re.escape(amount)}(?!\w|[.,]\d)", quote))


def _currency_in_quote(currency: str, quote: str) -> bool:
    """Allow digits beside the currency, but never read the dollar sign in CA$ as USD."""
    return bool(currency.strip() and re.search(rf"(?<![A-Za-z]){re.escape(currency)}(?![A-Za-z])", quote))


def _supports(name: str, value: object, quote: str, currency: str | None) -> bool:
    if isinstance(value, date):
        return _date_in_quote(value, quote)
    if isinstance(value, str):
        if name == "confirmed_by":
            return contains_identifier(quote, value)
        if name == "unclear_validity":
            return value in quote
        if name == "invoice_amount":
            return _amount_in_quote(value, currency, quote)
        if name == "invoice_currency":
            return _currency_in_quote(value, quote)
    # Role and judgment fields require a full quote rather than context expansion from a short phrase.
    return not isinstance(value, (Enum, bool)) or len(quote.strip()) >= 15


def check_reading(reading: DocReading, text: str) -> DocReading:
    """Keep supported values and clear both halves of an unsupported fact."""
    fields = reading.model_dump()
    rejected_boundary = None
    currency = reading.invoice_currency.value
    for name in DocReading.model_fields:
        fact = getattr(reading, name)
        if not isinstance(fact, Stated) or fact.value is None:
            continue
        fragment = _source_fragment(fact.quote, text)
        # Context may explain an extracted value, but must never supply it.
        quote = _with_context(fragment, text) if _supports(name, fact.value, fragment, currency) else fragment
        fields[name]["quote"] = quote
        if not has_quote(quote, text) or not _supports(name, fact.value, quote, currency):
            fields[name] = {"value": None, "quote": None}
            if name in ("valid_from", "valid_until"):
                if has_quote(quote, text):
                    rejected_boundary = quote
                elif reading.result.value == AuthorityResult.CONFIRMED:
                    # An unsupported quote cannot be cited as a boundary or justify approval.
                    fields["result"] = {"value": None, "quote": None}

    # A stated but unreadable boundary must never qualify for an omitted-date exception.
    if ambiguity := _ambiguous_validity(text):
        fields["unclear_validity"] = ambiguity
    elif rejected_boundary and fields["unclear_validity"]["value"] is None:
        fields["unclear_validity"] = Stated[str](value=rejected_boundary, quote=rejected_boundary)

    for name in ("account_numbers", "invoice_numbers"):
        supported = []
        for item in fields[name]:
            fragment = _source_fragment(item["quote"], text)
            if not contains_identifier(fragment, item["value"]):
                continue
            quote = _with_context(fragment, text)
            if (
                has_quote(quote, text)
                and contains_identifier(quote, item["value"])
                and contains_identifier(text, item["value"])
            ):
                supported.append({**item, "quote": quote})
        fields[name] = supported
    invoices = {item["value"] for item in fields["invoice_numbers"]}
    accounts = {item["value"] for item in fields["account_numbers"]}
    # A quote spanning two accounts cannot establish which one belongs to this invoice.
    links = []
    for link in reading.invoice_accounts:
        if link.invoice_number not in invoices or link.account_number not in accounts:
            continue
        fragment = _source_fragment(link.quote, text)
        if not (
            contains_identifier(fragment, link.invoice_number) and contains_identifier(fragment, link.account_number)
        ):
            continue
        quote = _with_context(fragment, text)
        if (
            has_quote(quote, text)
            and contains_identifier(quote, link.invoice_number)
            and {a for a in accounts if contains_identifier(quote, a)} == {link.account_number}
        ):
            links.append(link.model_copy(update={"quote": quote}))
    fields["invoice_accounts"] = links
    return DocReading.model_validate(fields)
