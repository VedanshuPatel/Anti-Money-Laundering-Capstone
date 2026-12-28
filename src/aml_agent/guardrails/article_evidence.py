"""Check evidence from one article before comparing it with the registry."""

import re

from aml_agent.contracts import Article, ArticleReading, Stated
from aml_agent.guardrails.document_evidence import has_quote


def check_article(reading: ArticleReading, article: Article) -> ArticleReading:
    """Clear unsupported facts. A quote cannot cross the headline/body boundary."""

    def supported(quote: str | None, literal: object | None, *, allow_compound: bool = True) -> bool:
        if not quote or not (has_quote(quote, article.headline.text) or has_quote(quote, article.text.text)):
            return False
        if literal is None:
            return True
        text = str(literal).strip()
        right = r"(?!(?:\w|-(?:\d|(?-i:[A-Z]))))" if allow_compound else r"(?![\w-])"
        return bool(text and re.search(rf"(?<![\w-]){re.escape(text)}{right}", quote, re.IGNORECASE))

    data = reading.model_dump()
    for name in ArticleReading.model_fields:
        fact = getattr(reading, name)
        if isinstance(fact, Stated) and fact.value is not None:
            literal = None if name in {"subject_kind", "subject_role", "status", "offence"} else fact.value
            if not supported(fact.quote, literal, allow_compound=name != "registration_id"):
                data[name] = {"value": None, "quote": None}
    for name in ("named_associates", "covered_charges"):
        data[name] = [item for item in getattr(reading, name) if supported(item.quote, item.value)]
    return ArticleReading.model_validate(data)
