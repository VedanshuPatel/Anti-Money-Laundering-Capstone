"""Select evidence from this alert's retrieved sources independently of both model opinions."""

from collections.abc import Iterator, Mapping

from aml_agent.agents.case_note import mentions_invoice
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import (
    CaseFacts,
    Citation,
    Decision,
    DocReading,
    GuardrailViolation,
    ReviewFailure,
    StatedPurpose,
)
from aml_agent.guardrails.document_evidence import has_quote, named_role
from aml_agent.policy.authority import readable_documents

NEUTRAL_CLAIM = "The source contains this statement."
"""A claim that code can check: the quote is in the source."""


def repair_citations(items: tuple[Citation, ...], failures: tuple[ReviewFailure, ...]) -> tuple[Citation, ...]:
    """Keep supported evidence in order. Preserve one exact passage per otherwise uncovered source."""
    rejected = {failure.field for failure in failures}
    keep = [f"citations[{i}].claim" not in rejected for i in range(len(items))]
    covered = {item.source_id for item, ok in zip(items, keep, strict=True) if ok}
    result = []
    for item, ok in zip(items, keep, strict=True):
        if ok:
            result.append(item)
        elif item.source_id not in covered:
            result.append(item.model_copy(update={"claim": NEUTRAL_CLAIM}))
            covered.add(item.source_id)
    return tuple(result)


def _excerpt(text: str) -> str:
    """Keep the first substantive passage when there is no more specific checked quote."""
    passage = next(
        (line.strip() for line in text.splitlines() if len(line.strip()) >= 15 and not line.startswith("#")), ""
    )
    return (passage or text.strip())[:400].rstrip()


def _policy(policy_id: str, text: str, decision: Decision) -> Iterator[Citation]:
    # Prefer the operative clauses over policy headers, including on a closure.
    lines = text.splitlines()
    matched = False
    for verdict in decision.verdicts:
        if verdict.code not in decision.reasons or not verdict.rule_id.startswith(policy_id + "."):
            continue
        clause = next((line for line in lines if verdict.code in line), None)
        if clause:
            yield Citation(source_id=policy_id, claim=f"The procedure defines {verdict.code}.", quote=clause)
            matched = True
    if matched:
        return
    prefix = "Recommend closure" if policy_id.startswith("POL-ALERT-") else "Screen every entity"
    clause = next((line for line in lines if line.startswith(prefix)), None)
    if clause:
        claim = (
            "The procedure sets the closure condition."
            if prefix.startswith("Recommend")
            else "The procedure defines who must be screened."
        )
    else:
        clause = _excerpt(text)
        claim = f"The case uses the retrieved procedure {policy_id}."
    yield Citation(source_id=policy_id, claim=claim, quote=clause)


def _document(doc_id: str, reading: DocReading, text: str) -> Iterator[Citation]:
    # The judge sees a single passage. Document classification and inferred roles need the wider case.
    evidence: list[tuple[str | None, str]] = []
    for party, action in (
        (reading.made_by, "made the record"),
        (reading.supplied_by, "supplied the record"),
        (reading.confirmed_by_role, "gave the confirmation"),
    ):
        if role := named_role(party):
            evidence.append((party.quote, f"The {role} {action}."))
    if reading.result.value:
        outcome = reading.result.value.replace("_", " ")
        evidence.append((reading.result.quote, f"The recorded authority result was {outcome}."))
    if reading.contact_source.value:
        source = reading.contact_source.value.replace("_", " ")
        evidence.append((reading.contact_source.quote, f"The contact source was {source}."))
    if reading.stated_purpose.quote:
        if reading.stated_purpose.value == StatedPurpose.SUPPLIER_INVOICE:
            purpose = (
                "The stated purpose is payment of a supplier invoice."
                if mentions_invoice(reading)
                else "The stated purpose is a supplier payment."
            )
        else:
            purpose = "The passage describes the purpose of the payment."
        evidence.append((reading.stated_purpose.quote, purpose))
    # A dated event alone need not start or end a period of authority. The rules evaluate validity separately.
    for date in (reading.made_on, reading.valid_from, reading.valid_until):
        if date.quote:
            evidence.append((date.quote, f"The record mentions {date.value}."))
    evidence.extend(
        [
            (reading.confirmed_by.quote, f"The record attributes confirmation to {reading.confirmed_by.value}."),
            (reading.unclear_validity.quote, "The validity period is unclear."),
            *(
                (link.quote, f"The record links {link.invoice_number} to account {link.account_number}.")
                for link in reading.invoice_accounts
            ),
            *((item.quote, f"The record names account {item.value}.") for item in reading.account_numbers),
            *((item.quote, f"The record names invoice {item.value}.") for item in reading.invoice_numbers),
        ]
    )
    by_quote: dict[str, list[str]] = {}
    for quote, claim in evidence:
        if quote and has_quote(quote, text):
            by_quote.setdefault(quote, []).append(claim)
    for quote, claims in by_quote.items():
        yield Citation(source_id=doc_id, claim=" ".join(dict.fromkeys(claims)), quote=quote)
    if not by_quote:
        yield Citation(source_id=doc_id, claim=f"Document {doc_id} contains this statement.", quote=_excerpt(text))


def citations(
    facts: CaseFacts, decision: Decision, sources: CaseSources, policies: Mapping[str, str]
) -> tuple[Citation, ...]:
    """Never invent a quote or silently drop a source if the handoff is incomplete."""
    documents = sources.document_texts(facts)
    articles = sources.article_texts(facts)
    result: list[Citation] = []
    for policy_id in decision.policy_ids:
        result.extend(_policy(policy_id, policies[policy_id], decision))
    too_short: set[str] = set()
    for doc in readable_documents(facts):
        if doc.reading and doc.doc_id in documents:
            text = documents[doc.doc_id]
            if len(text.strip()) < 15:
                # Plan B-05 exempts only a retrieved document that cannot supply a valid quote.
                too_short.add(doc.doc_id)
                continue
            result.extend(_document(doc.doc_id, doc.reading, text))
    seen: set[str] = set()
    for article in facts.screening.articles:
        key, reading = article.article_id, article.reading
        if not reading or key not in articles or key in seen:
            continue
        seen.add(key)
        headline, body = articles[key]
        included: set[str] = set()
        for quote, claim in (
            (reading.allegation.quote, f"The article reports an allegation of {reading.allegation.value}."),
            (reading.status.quote, f"The article describes the status as {reading.status.value}."),
            (reading.subject_name.quote, f"The article names {reading.subject_name.value}."),
        ):
            if quote and quote not in included and (has_quote(quote, body) or has_quote(quote, headline)):
                result.append(Citation(source_id=key, claim=claim, quote=quote))
                included.add(quote)
        if not included:
            quote = _excerpt(body) if len(body.strip()) >= 15 else _excerpt(headline)
            result.append(Citation(source_id=key, claim=f"This passage appears in article {key}.", quote=quote))

    required = {
        *decision.required_citations,
        *decision.policy_ids,
        *(d.doc_id for d in readable_documents(facts)),
        *(a.article_id for a in facts.screening.articles if a.reading),
    }
    if required - too_short - {c.source_id for c in result} or any(len(c.quote.strip()) < 15 for c in result):
        raise GuardrailViolation("Missing or unusable required citation source")
    return tuple(result)
