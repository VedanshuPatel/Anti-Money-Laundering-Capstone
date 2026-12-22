"""BP-16. Exercise the policy engine with checked document facts from an alert."""

import pytest

from aml_agent.contracts import DocFacts, DocReading, ReasonCode
from tests.unit.policy._facts import case, decision, flow, reasons, source, verdict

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
    return DocFacts(doc_id=doc_id, reading=DocReading.model_validate(data), source=source(doc_id, "document"))


def _invoice(account="NMB-1", *, number=INVOICE, **fields):
    return _document("INV", "invoice", invoices=(number,), accounts=(account,), made_by="supplier", **fields)


def _case(*documents, review=CURRENT):
    found = [doc.doc_id for doc in documents if doc.reading and doc.reading.names_account(ACCOUNT)]
    payment = flow("CUST", "X")
    payment["payment_date"] = payment["hops"][0]["date"] = "2026-05-10"
    facts = case(review, alert_date="2026-05-11", flow=payment, documents=documents, account_found_in=found)
    alert = facts.alert.model_copy(update={"documents": tuple(doc.doc_id for doc in documents)})
    return facts.model_copy(update={"alert": alert})


@pytest.mark.parametrize("review", [EARLIER, CURRENT], ids=["2025", "2026"])
@pytest.mark.parametrize(
    ("account", "expected"), [(ACCOUNT, set()), ("NMB-1", {"payee_authority"})], ids=["direct", "other"]
)
def test_invoice_account_decides_whether_authority_is_needed(review, account, expected):
    facts = _case(_invoice(account), review=review)

    result = reasons(facts)

    assert result == expected


def _callback(doc_id="CALL", *, invoice=INVOICE, account=ACCOUNT, **changes):
    fields = {
        "made_by": "bank",
        "contact_source": "details_on_file",
        "result": "confirmed",
        "confirmed_by": "supplier finance director",
        "made_on": "2026-05-05",
        "valid_until": "2026-08-01",
    }
    fields.update(changes)
    return _document(doc_id, "callback_record", invoices=(invoice,), accounts=(account,), **fields)


@pytest.mark.parametrize(
    ("review", "changes", "supported"),
    [
        pytest.param(CURRENT, {}, True, id="A-01-confirmed"),
        pytest.param(CURRENT, {"made_by": "supplier"}, False, id="I-02-verified-by-supplier"),
        pytest.param(CURRENT, {"result": "not_reached"}, False, id="A-01-unanswered"),
        pytest.param(CURRENT, {"confirmed_by": None}, False, id="A-01-no-confirmer"),
        pytest.param(CURRENT, {"invoice": "INV-813"}, False, id="A-02-other-invoice"),
        pytest.param(CURRENT, {"account": "NMB-3"}, False, id="A-02-other-account"),
        pytest.param(CURRENT, {"valid_until": "2026-05-09"}, False, id="A-03-expired"),
        pytest.param(CURRENT, {"valid_until": "2026-05-10"}, True, id="A-03-last-day-OP-06"),
        pytest.param(CURRENT, {"valid_from": "2026-05-11"}, False, id="A-03-not-yet-valid"),
        pytest.param(CURRENT, {"made_on": "2026-05-12"}, False, id="A-04-late"),
        pytest.param(CURRENT, {"made_on": "2026-05-12", "valid_from": "2026-05-10"}, True, id="A-04-retroactive"),
        pytest.param(CURRENT, {"contact_source": "details_supplied_with_request"}, False, id="A-05-new-number"),
        pytest.param(EARLIER, {"contact_source": "details_supplied_with_request"}, True, id="A-05-2025"),
        pytest.param(CURRENT, {"contact_source": None}, False, id="A-06-OP-20-2026"),
        pytest.param(EARLIER, {"contact_source": None}, True, id="A-06-OP-20-2025"),
        pytest.param(CURRENT, {"made_by": None}, True, id="A-07-bank-file"),
        pytest.param(CURRENT, {"made_by": None, "supplied_by": "customer"}, False, id="A-07-customer-copy"),
        pytest.param(CURRENT, {"valid_until": None}, False, id="A-03-no-validity-OP-05-2026"),
        pytest.param(EARLIER, {"valid_until": None}, False, id="A-03-no-validity-OP-05-2025"),
        pytest.param(CURRENT, {"made_on": None}, False, id="A-13-OP-22-unknown-date"),
    ],
)
def test_callback_support_requires_matching_identifiers_and_valid_bank_confirmation(review, changes, supported):
    facts = _case(_invoice(), _callback(**changes), review=review)

    result = reasons(facts)

    assert ("payee_authority" not in result) is supported


def _customer(purpose="supplier_invoice"):
    return _document("NOTE", "customer_explanation", made_by="customer", stated_purpose=purpose)


@pytest.mark.parametrize(
    ("docs", "expected", "flag"),
    [
        pytest.param([], set(), "unclear_payment_purpose", id="A-11-OP-31-unexplained"),
        pytest.param([_invoice(), _customer("other")], set(), None, id="A-11-loan"),
        pytest.param([_customer()], {"payee_authority"}, "missing_invoice", id="A-12-OP-21-missing"),
        pytest.param([_customer(), _callback()], set(), "missing_invoice", id="A-12-valid-alternative"),
        pytest.param(
            [_customer(), _invoice(ACCOUNT, number="INV-219")],
            {"payee_authority"},
            "missing_invoice",
            id="A-12-unrelated-invoice",
        ),
        pytest.param(
            [_customer(), DocFacts(doc_id="UNKNOWN", reading=None)], set(), "document_unreadable", id="OP-27-unreadable"
        ),
    ],
)
def test_customer_statement_determines_the_relevant_invoice_and_note(docs, expected, flag):
    facts = _case(*docs)

    result = decision(facts)

    assert (set(result.reasons), [f.code for f in result.flags]) == (expected, [flag] if flag else [])


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        pytest.param("NMB 2", set(), id="space"),
        pytest.param("NMB2", set(), id="compact"),
        pytest.param("NM-B-2", set(), id="hyphens"),
        pytest.param("NMB-20", {"payee_authority"}, id="longer"),
        pytest.param("****2", {"payee_authority"}, id="masked"),
        pytest.param("NMB/2", {"payee_authority"}, id="unapproved-separator"),
    ],
)
def test_account_comparison_ignores_only_spaces_and_hyphens(printed, expected):
    facts = _case(_invoice(printed))

    result = reasons(facts)

    assert result == expected


def test_account_missing_from_the_document_cannot_support_closure():
    facts = _case(_invoice(ACCOUNT))
    checked = facts.documents.model_copy(update={"account_found_in": ()})

    result = reasons(facts.model_copy(update={"documents": checked}))

    assert result == {"payee_authority"}


@pytest.mark.parametrize(
    ("denial", "expected", "deciding"),
    [
        pytest.param({"made_on": "2026-05-08", "result": "withdrawn"}, {"payee_authority"}, "STOP", id="withdrawn"),
        pytest.param({"made_on": "2026-05-04"}, set(), "CALL", id="reconfirmed"),
        pytest.param({"made_on": "2026-05-05"}, {"payee_authority"}, None, id="same-day"),
        pytest.param({"made_on": None}, {"payee_authority"}, None, id="unknown-date"),
    ],
)
def test_latest_reliable_record_decides_a_conflict(denial, expected, deciding):
    stop = _callback("STOP", **{"result": "denied", "valid_until": None, **denial})
    facts = _case(_invoice(), stop, _callback())

    result = decision(facts)

    inputs = next(v.inputs for v in result.verdicts if v.code == ReasonCode.PAYEE_AUTHORITY)
    assert (set(result.reasons), inputs["deciding_record"], inputs["opposing_records"], result.flags[0].code) == (
        expected,
        deciding,
        "STOP",
        "authority_conflict",
    )


@pytest.mark.parametrize(
    "ignored",
    [
        pytest.param({"made_on": "2026-05-11"}, id="after-payment"),
        pytest.param({"valid_from": "2026-05-11"}, id="withdrawal-effective-later"),
        pytest.param({"valid_until": "2026-05-09"}, id="denial-period-ended"),
        pytest.param({"made_by": "customer"}, id="not-bank"),
        pytest.param({"invoice": "INV-813"}, id="unrelated"),
    ],
)
def test_unrelated_denial_cannot_overturn_a_valid_confirmation(ignored):
    facts = _case(_invoice(), _callback(), _callback("STOP", result="denied", **ignored))

    result = decision(facts)

    assert (result.reasons, result.flags) == ((), ())


@pytest.mark.parametrize(
    ("review", "changes", "accepted"),
    [
        pytest.param(EARLIER, {}, True, id="A-08-open-ended"),
        pytest.param(EARLIER, {"valid_until": "2026-05-10"}, True, id="last-day"),
        pytest.param(EARLIER, {"valid_until": "2026-05-09"}, False, id="expired"),
        pytest.param(EARLIER, {"made_on": "2026-05-11"}, False, id="late"),
        pytest.param(EARLIER, {"made_on": None}, False, id="undated"),
        pytest.param(EARLIER, {"signed": False}, False, id="unsigned"),
        pytest.param(EARLIER, {"signed": None}, False, id="signature-unstated"),
        pytest.param(EARLIER, {"supplier_letterhead": None}, False, id="no-letterhead"),
        pytest.param(EARLIER, {"made_by": "payee"}, False, id="payee"),
        pytest.param(EARLIER, {"invoices": ("INV-813",)}, False, id="different-invoice"),
        pytest.param(EARLIER, {"accounts": ("NMB-3",)}, False, id="different-account"),
        pytest.param(EARLIER, {"result": "withdrawn"}, False, id="withdrawn"),
        pytest.param(CURRENT, {}, False, id="2026-requires-bank-check"),
    ],
)
def test_signed_supplier_letter_can_authorise_collection_under_the_2025_edition(review, changes, accepted):
    fields = {
        "made_by": "supplier",
        "supplied_by": "customer",
        "signed": True,
        "supplier_letterhead": True,
        "made_on": "2026-05-05",
        "accounts": (ACCOUNT,),
    }
    letter = _document("LETTER", "supplier_letter", **{**fields, **changes})
    facts = _case(_invoice(), letter, review=review)

    result = reasons(facts)

    assert ("payee_authority" not in result) is accepted


@pytest.mark.parametrize(
    ("amount", "currency", "flags"),
    [
        pytest.param("1,000.00", "USD", [], id="same"),
        pytest.param("1001", "USD", ["invoice_amount_mismatch"], id="other-total"),
        pytest.param("999.99", "EUR", ["invoice_currency_mismatch"], id="foreign"),
        pytest.param("999", None, [], id="unknown-currency"),
    ],
)
def test_invoice_discrepancies_go_to_the_note_without_adding_a_reason(amount, currency, flags):
    facts = _case(_invoice(ACCOUNT, invoice_amount=amount, invoice_currency=currency))

    result = decision(facts)

    assert (result.reasons, [(f.code, f.subject_id) for f in result.flags]) == ((), [(code, "INV") for code in flags])


def test_authority_verdict_cites_the_payment_invoice_and_both_sides_of_a_conflict():
    stop = _callback("STOP", made_on="2026-05-08", result="withdrawn")
    facts = _case(_invoice(), stop, _callback())

    result = verdict(facts, "payee_authority")

    assert {item.record_id for item in result.evidence} == {"TX-1", "INV", "STOP", "CALL"}


def test_missing_manifest_document_is_a_failed_check_for_the_draft():
    facts = _case(_invoice())
    manifest = facts.alert.model_copy(update={"documents": ("INV", "MISSING")})

    result = decision(facts.model_copy(update={"alert": manifest}))

    assert ("document_unreadable", "MISSING") in {(f.code, f.subject_id) for f in result.failed_checks}


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        pytest.param([], {"payee_authority"}, id="uncovered"),
        pytest.param([_callback(invoice="INV-813")], set(), id="covered"),
        pytest.param([_callback()], {"payee_authority"}, id="same-invoice-twice"),
    ],
)
def test_direct_support_for_one_invoice_does_not_cover_a_second_cited_invoice(second, expected):
    claim = _document("CLAIM", "customer_explanation", invoices=(INVOICE, "INV-813"), stated_purpose="supplier_invoice")
    facts = _case(_invoice(ACCOUNT), claim, *second)

    result = reasons(facts)

    assert result == expected


def test_callback_outside_the_alert_manifest_cannot_supply_authority():
    facts = _case(_invoice(), _callback())
    manifest = facts.alert.model_copy(update={"documents": ("INV",)})

    result = decision(facts.model_copy(update={"alert": manifest}))

    assert (set(result.reasons), "CALL" in result.required_citations) == ({"payee_authority"}, False)
