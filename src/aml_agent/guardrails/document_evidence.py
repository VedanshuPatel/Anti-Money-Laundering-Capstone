"""Check document readings against the text actually supplied to the model."""

from aml_agent.contracts import DocReading, Stated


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
    return DocReading.model_validate(fields)
