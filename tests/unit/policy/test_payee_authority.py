"""BP-16. Exercise the policy engine with checked document facts from an alert."""

import pytest

from aml_agent.contracts import DocFacts, DocReading, ReasonCode
from tests.unit.policy._facts import case, decision, reasons, verdict

ACCOUNT = "NMB-2"
INVOICE = "INV-812"
EARLIER = "2026-06-01"
CURRENT = "2026-08-09"


def _document(doc_id, kind, *, invoices=(INVOICE,), accounts=(), **values):
    values["kind"] = kind
    data = {}
    for field in DocReading.model_fields:
        value = values.get(field)
        data[field] = {"value": value, "quote": f"The document states {value}." if value is not None else None}
    data["invoice_numbers"] = [{"value": number, "quote": f"Invoice number {number}."} for number in invoices]
    data["account_numbers"] = [{"value": number, "quote": f"Pay into account {number}."} for number in accounts]
    return DocFacts(doc_id=doc_id, reading=DocReading.model_validate(data))


def _invoice(account="NMB-1", *, number=INVOICE, **fields):
    return _document("INV", "invoice", invoices=(number,), accounts=(account,), made_by="supplier", **fields)


def _case(*documents, review=CURRENT):
    found = [doc.doc_id for doc in documents if doc.reading and any(a.value == ACCOUNT for a in doc.reading.account_numbers)]
    facts = case(review, documents=documents, account_found_in=found)
    alert = facts.alert.model_copy(update={"documents": tuple(doc.doc_id for doc in documents)})
    return facts.model_copy(update={"alert": alert})


@pytest.mark.parametrize("review", [EARLIER, CURRENT], ids=["2025", "2026"])
@pytest.mark.parametrize("account, expected", [(ACCOUNT, set()), ("NMB-1", {"payee_authority"})], ids=["direct", "other"])
def test_invoice_account_decides_whether_authority_is_needed(review, account, expected):
    facts = _case(_invoice(account), review=review)

    result = reasons(facts)

    assert result == expected
