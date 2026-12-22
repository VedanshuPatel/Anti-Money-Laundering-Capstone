"""Assess the triggering payment under POL-ALERT §4 and §5 using only saved facts."""

from datetime import date

from aml_agent.contracts import (
    AuthorityResult,
    CaseFacts,
    ContactSource,
    DocKind,
    DocReading,
    ReasonCode,
    RecordParty,
    Verdict,
    VerdictStatus,
)
from aml_agent.policy.editions import Parameters


def payee_authority_2025(facts: CaseFacts, parameters: Parameters) -> Verdict:
    return _assess(facts, parameters, modern=False)


def payee_authority_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    return _assess(facts, parameters, modern=True)


def _bank_check(record: DocReading, modern: bool) -> bool:
    on_file = record.contact_source.value == ContactSource.DETAILS_ON_FILE
    if record.made_by.value is None:
        return on_file and record.supplied_by.value not in (RecordParty.CUSTOMER, RecordParty.PAYEE)
    return record.made_by.value == RecordParty.BANK and (on_file or not modern)


def _valid(record: DocReading, paid: date) -> bool:
    """An explicit start can establish retrospective coverage (Q11). Both endpoints count."""
    made = record.made_on.value
    start = record.valid_from.value or made
    end = record.valid_until.value
    return made is not None and start is not None and end is not None and start <= paid <= end


def _names(record: DocReading, account: str | None) -> bool:
    return any(item.value == account for item in record.account_numbers)


def _assess(facts: CaseFacts, parameters: Parameters, *, modern: bool) -> Verdict:
    account, paid = facts.flow.credited_account, facts.flow.payment_date
    readings = {doc.doc_id: doc.reading for doc in facts.documents.documents if doc.reading}
    invoices = [record for record in readings.values() if record.kind.value == DocKind.INVOICE]
    numbers = {item.value for invoice in invoices for item in invoice.invoice_numbers}
    direct = any(_names(invoice, account) for invoice in invoices)
    confirmed = any(
        record.kind.value == DocKind.CALLBACK_RECORD
        and _bank_check(record, modern)
        and record.result.value == AuthorityResult.CONFIRMED
        and record.confirmed_by.value
        and any(item.value in numbers for item in record.invoice_numbers)
        and _names(record, account)
        and paid is not None
        and _valid(record, paid)
        for record in readings.values()
    )
    applies = bool(invoices and account and not direct and not confirmed)
    return Verdict(
        code=ReasonCode.PAYEE_AUTHORITY,
        rule_id=f"{parameters.alert_rules}.payee_authority",
        status=VerdictStatus.APPLIES if applies else VerdictStatus.DOES_NOT_APPLY,
        inputs={
            "credited_account": account,
            "payment_date": paid.isoformat() if paid else None,
            "invoices": ", ".join(sorted(numbers)),
            "direct": direct,
            "confirmed": confirmed,
        },
        evidence=tuple(hop.source for hop in facts.flow.hops[:1]),
    )
