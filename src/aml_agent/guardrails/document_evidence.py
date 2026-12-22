"""Check document readings against the text actually supplied to the model."""

import re

from aml_agent.contracts import DocReading, Stated


def contains_identifier(text: str, value: str) -> bool:
    """Match the complete identifier, preserving its spaces and hyphens."""
    return bool(value.strip()) and re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", text) is not None


def has_quote(quote: str | None, text: str) -> bool:
    """Apply the minimum quote length and exact slice requirements."""
    return quote is not None and len(quote.strip()) >= 15 and quote in text


def check_reading(reading: DocReading, text: str) -> DocReading:
    """Keep supported values and clear both halves of an unsupported fact."""
    fields = reading.model_dump()
    for name in DocReading.model_fields:
        fact = getattr(reading, name)
        if isinstance(fact, Stated) and not has_quote(fact.quote, text):
            fields[name] = {"value": None, "quote": None}
    for name in ("account_numbers", "invoice_numbers"):
        fields[name] = [
            item
            for item in fields[name]
            if has_quote(item["quote"], text)
            and contains_identifier(item["quote"], item["value"])
            and contains_identifier(text, item["value"])
        ]
    return DocReading.model_validate(fields)
