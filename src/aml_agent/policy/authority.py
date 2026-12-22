"""Assess the triggering payment under POL-ALERT §4 and §5 using only saved facts."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from aml_agent.contracts import (
    AuthorityResult,
    CaseFacts,
    ContactSource,
    DocFacts,
    DocKind,
    DocReading,
    Flag,
    ReasonCode,
    RecordParty,
    SourceSystem,
    StatedPurpose,
    Verdict,
    VerdictStatus,
)
from aml_agent.policy.editions import Parameters


def payee_authority_2025(facts: CaseFacts, parameters: Parameters) -> Verdict:
    return _assess(facts, parameters, edition_2026=False)


def payee_authority_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    return _assess(facts, parameters, edition_2026=True)


def bank_initiated_callback(record: DocReading, *, edition_2026: bool) -> bool:
    """Check provenance only. Supplier confirmation and date coverage are separate requirements."""
    if edition_2026 and record.supplied_by.value not in (None, RecordParty.BANK):
        return False
    on_file = record.contact_source.value == ContactSource.DETAILS_ON_FILE
    if record.made_by.value is None:
        return on_file and record.supplied_by.value not in (RecordParty.CUSTOMER, RecordParty.PAYEE)
    return record.made_by.value == RecordParty.BANK and (on_file or not edition_2026)


def _valid(record: DocReading, paid: date) -> bool:
    """An explicit start can establish retrospective coverage (Q11). Both endpoints count."""
    made = record.made_on.value
    start = record.valid_from.value or made
    end = record.valid_until.value
    return made is not None and start is not None and end is not None and start <= paid <= end


@dataclass(frozen=True)
class _Record:
    doc_id: str
    made: date | None
    supports: bool


def _eligible(record: DocReading, edition_2026: bool) -> bool:
    if record.kind.value == DocKind.CALLBACK_RECORD:
        return bank_initiated_callback(record, edition_2026=edition_2026)
    return (
        not edition_2026
        and record.kind.value == DocKind.SUPPLIER_LETTER
        and record.made_by.value == RecordParty.SUPPLIER
        and record.signed.value is True
        and record.supplier_letterhead.value is True
    )


def _records(
    matching: dict[str, DocReading], number: str, account: str, paid: date, edition_2026: bool
) -> Iterator[_Record]:
    for doc_id, record in matching.items():
        if not _eligible(record, edition_2026) or number not in record.invoices_for(account):
            continue
        made = record.made_on.value
        if record.result.value in (AuthorityResult.DENIED, AuthorityResult.WITHDRAWN):
            # A withdrawal takes effect when made. A later record needs explicit retrospective coverage.
            if (record.valid_from.value or paid) > paid or (record.valid_until.value or paid) < paid:
                continue
            if made is None or made <= paid or _valid(record, paid):
                yield _Record(doc_id, made, False)
        if record.result.value != AuthorityResult.CONFIRMED or record.unclear_validity.value is not None:
            continue
        if record.kind.value == DocKind.SUPPLIER_LETTER:
            open_ended = record.valid_until.value is None and made is not None and made < paid
            if (open_ended and (record.valid_from.value or paid) <= paid) or _valid(record, paid):
                yield _Record(doc_id, made, True)
        elif (
            record.confirmed_by_role.value == RecordParty.SUPPLIER
            and (record.confirmed_by.value or "").strip()
            and _valid(record, paid)
        ):
            yield _Record(doc_id, made, True)


def _latest(records: list[_Record]) -> _Record | None:
    """OP-24: conflicting decisions with no reliable order cannot support payment."""
    if not records or any(record.made is None for record in records):
        return None
    last = max(record.made for record in records if record.made)
    latest = [record for record in records if record.made == last]
    if len({record.supports for record in latest}) > 1:
        return None
    return min(latest, key=lambda record: record.doc_id)


def readable_documents(facts: CaseFacts) -> Iterator[DocFacts]:
    """Restrict both the verdict and its citations to the alert's own documents."""
    for doc in facts.documents.documents:
        if doc.doc_id not in facts.alert.documents or doc.reading is None:
            continue
        if doc.source and (doc.source.system != SourceSystem.DOCUMENT or doc.source.record_id != doc.doc_id):
            continue
        yield doc


def _assess(facts: CaseFacts, parameters: Parameters, *, edition_2026: bool) -> Verdict:
    account, paid = facts.flow.credited_account, facts.flow.payment_date
    documents = tuple(readable_documents(facts))
    readings = {doc.doc_id: doc.reading for doc in documents if doc.reading}
    unreadable = bool(set(facts.alert.documents) - readings.keys())
    invoices = [record for record in readings.values() if record.kind.value == DocKind.INVOICE]
    explanations = [r for r in readings.values() if r.kind.value == DocKind.CUSTOMER_EXPLANATION]
    other = any(r.stated_purpose.value == StatedPurpose.OTHER for r in explanations)
    claims = [r for r in explanations if r.stated_purpose.value == StatedPurpose.SUPPLIER_INVOICE]
    cited = {item.value for r in claims for item in r.invoice_numbers}
    available = {item.value for invoice in invoices for item in invoice.invoice_numbers}
    numbers = cited or available
    if cited:
        invoices = [r for r in invoices if any(item.value in cited for item in r.invoice_numbers)]
    missing = bool(claims and (not invoices or cited - available))
    in_scope = bool(claims) or (bool(invoices) and not other)
    matching = {
        doc_id: r
        for doc_id, r in readings.items()
        if doc_id in facts.documents.account_found_in and account and r.names_account(account)
    }
    direct_invoices = [r for r in matching.values() if r in invoices and r.made_by.value == RecordParty.SUPPLIER]
    direct_numbers = {number for r in direct_invoices if account for number in r.invoices_for(account)}
    direct = (
        cited <= direct_numbers
        if cited
        else bool(direct_numbers) or any(not r.invoice_numbers and len(r.account_numbers) == 1 for r in direct_invoices)
    )
    # With an explicit list, one confirmed invoice cannot settle the rest.
    groups = {
        number: list(_records(matching, number, account, paid, edition_2026))
        for number in sorted(numbers - direct_numbers)
        if in_scope and account and paid and not direct
    }
    records = {record for group in groups.values() for record in group}
    decisions = [_latest(group) for group in groups.values()]
    deciding = {item.doc_id for item in decisions if item}
    supports = [item is not None and item.supports for item in decisions]
    confirmed = bool(supports) and (all(supports) if cited else any(supports))
    conflict = any(len({r.supports for r in group}) > 1 for group in groups.values())
    applies = bool(in_scope and account and paid and not unreadable and not direct and not confirmed)
    return Verdict(
        code=ReasonCode.PAYEE_AUTHORITY,
        rule_id=f"{parameters.alert_rules}.payee_authority",
        status=VerdictStatus.APPLIES if applies else VerdictStatus.DOES_NOT_APPLY,
        inputs={
            "credited_account": account,
            "payment_date": paid.isoformat() if paid else None,
            "documents": ", ".join(sorted(readings)),
            "invoices": ", ".join(sorted(numbers)),
            "direct": direct,
            "confirmed": confirmed,
            "deciding_record": ", ".join(sorted(deciding)) or None,
            "authority_conflict": conflict,
            "supporting_records": ", ".join(sorted(record.doc_id for record in records if record.supports)),
            "opposing_records": ", ".join(sorted(record.doc_id for record in records if not record.supports)),
            "missing_invoice": missing and not unreadable,
            "payment_purpose_conflict": bool(claims) and other,
            "unclear_payment_purpose": not (in_scope or other or unreadable),
        },
        evidence=(
            *(hop.source for hop in facts.flow.hops[:1]),
            *(doc.source for doc in documents if doc.source),
        ),
    )


def _invoice_flags(facts: CaseFacts) -> Iterator[Flag]:
    """The ledger is in USD. Never convert a foreign invoice or guess its units."""
    for doc in readable_documents(facts):
        invoice = doc.reading
        if not invoice or invoice.kind.value != DocKind.INVOICE:
            continue
        currency = invoice.invoice_currency.value
        if not currency:
            continue
        if currency.upper() not in ("USD", "US$", "$"):
            yield Flag(code="invoice_currency_mismatch", subject_id=doc.doc_id)
            continue
        total = invoice.invoice_amount.value
        if (
            not total
            or not facts.flow.hops
            or not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", total)
        ):
            continue
        if Decimal(total.replace(",", "")) != facts.flow.hops[0].amount:
            yield Flag(code="invoice_amount_mismatch", subject_id=doc.doc_id)


def authority_flags(facts: CaseFacts, verdicts: tuple[Verdict, ...]) -> Iterator[Flag]:
    """Carry evidence gaps to the case writer without manufacturing a reason code."""
    authority = next(v for v in verdicts if v.code == ReasonCode.PAYEE_AUTHORITY)
    yield from _invoice_flags(facts)
    if authority.inputs["authority_conflict"]:
        yield Flag(code="authority_conflict", subject_id=facts.alert.alert_id)
    for code in ("missing_invoice", "unclear_payment_purpose", "payment_purpose_conflict"):
        if authority.inputs[code]:
            yield Flag(code=code, subject_id=facts.alert.alert_id)
    yield from unreadable_documents(facts)


def unreadable_documents(facts: CaseFacts) -> Iterator[Flag]:
    """Hand incomplete reads to BP-17 and identify the missing record for the note."""
    readable = {doc.doc_id for doc in readable_documents(facts)}
    for doc_id in facts.alert.documents:
        if doc_id not in readable:
            yield Flag(code="document_unreadable", subject_id=doc_id)
