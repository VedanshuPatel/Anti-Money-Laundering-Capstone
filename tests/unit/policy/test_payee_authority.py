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
    for field, definition in DocReading.model_fields.items():
        if not definition.is_required() and field not in values:
            continue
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
        "confirmed_by_role": "supplier",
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
        pytest.param(CURRENT, {"confirmed_by": "payee", "confirmed_by_role": "payee"}, False, id="payee-confirmed"),
        pytest.param(CURRENT, {"confirmed_by_role": None}, False, id="unknown-confirmer-role"),
        pytest.param(
            EARLIER, {"confirmed_by": "customer", "confirmed_by_role": "customer"}, False, id="customer-confirmed"
        ),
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
        pytest.param(CURRENT, {"supplied_by": "customer"}, False, id="I-02-customer-copy"),
        pytest.param(CURRENT, {"supplied_by": "payee"}, False, id="I-02-payee-copy"),
        pytest.param(CURRENT, {"supplied_by": "bank"}, True, id="I-02-direct-from-bank"),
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
            [_customer(), DocFacts(doc_id="UNKNOWN", reading=None)],
            {"payee_authority"},
            "document_unreadable",
            id="OP-27-unreadable",
        ),
    ],
)
def test_customer_statement_determines_the_relevant_invoice_and_note(docs, expected, flag):
    facts = _case(*docs)

    result = decision(facts)

    assert (set(result.reasons), [f.code for f in result.flags]) == (expected, [flag] if flag else [])


@pytest.mark.parametrize(
    ("account", "expected"),
    [pytest.param("NMB-1", {"payee_authority"}, id="unsupported"), pytest.param(ACCOUNT, set(), id="supported")],
)
@pytest.mark.parametrize("invoice_first", [True, False], ids=["invoice-first", "other-first"])
def test_conflicting_customer_purposes_keep_the_invoice_check_active(account, expected, invoice_first):
    claim = _customer()
    other = _document("OTHER", "customer_explanation", invoices=(), made_by="customer", stated_purpose="other")
    notes = (claim, other) if invoice_first else (other, claim)
    facts = _case(_invoice(account), *notes)

    result = decision(facts)

    assert (set(result.reasons), [(f.code, f.subject_id) for f in result.flags]) == (
        expected,
        [("payment_purpose_conflict", facts.alert.alert_id)],
    )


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
        pytest.param(EARLIER, {"result": None}, False, id="signed-but-still-under-review"),
        pytest.param(EARLIER, {"result": "not_reached"}, False, id="no-positive-grant"),
        pytest.param(CURRENT, {}, False, id="2026-requires-bank-check"),
    ],
)
def test_signed_supplier_letter_can_authorise_collection_under_the_2025_edition(review, changes, accepted):
    fields = {
        "made_by": "supplier",
        "supplied_by": "customer",
        "result": "confirmed",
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


@pytest.mark.parametrize("kind", ["invoice", "callback_record"])
@pytest.mark.parametrize(
    ("links", "expected"),
    [
        pytest.param([], {"payee_authority"}, id="no-explicit-links"),
        pytest.param([(INVOICE, "NMB-1"), ("INV-813", ACCOUNT)], {"payee_authority"}, id="other-invoice"),
        pytest.param([(INVOICE, ACCOUNT), ("INV-813", "NMB-1")], set(), id="explicit-link"),
    ],
)
def test_payment_uses_only_the_account_linked_to_the_cited_invoice(kind, links, expected):
    original = _invoice() if kind == "invoice" else _callback()
    data = original.reading.model_dump()
    data["invoice_numbers"] = [{"value": n, "quote": f"Invoice number {n}."} for n in (INVOICE, "INV-813")]
    data["account_numbers"] = [{"value": n, "quote": f"Pay into account {n}."} for n in (ACCOUNT, "NMB-1")]
    data["invoice_accounts"] = [
        {"invoice_number": n, "account_number": a, "quote": f"Invoice {n} goes to {a}."} for n, a in links
    ]
    document = original.model_copy(update={"reading": DocReading.model_validate(data)})
    facts = _case(_customer(), document) if kind == "invoice" else _case(_invoice(), document)

    result = reasons(facts)

    assert result == expected


def _checked_document(doc, text, **values):
    from aml_agent.guardrails.document_evidence import check_reading

    data = doc.reading.model_dump(mode="json")
    for name, value in values.items():
        data[name] = {"value": value, "quote": text}
    for item in data.values():
        for part in item if isinstance(item, list) else [item]:
            if part["value"] is not None:
                part["quote"] = text
    reading = check_reading(DocReading.model_validate(data), text)
    return doc.model_copy(update={"reading": reading})


def _with_validity_text(doc, period, **values):
    text = f"On 2026-05-05 the supplier finance director confirmed INV-812 for NMB-2. {period}"
    return _checked_document(doc, text, **values)


@pytest.mark.parametrize(
    ("period", "values", "expected"),
    [
        pytest.param("Valid from 05/06/2026 until 2026-08-01.", {}, {"payee_authority"}, id="ambiguous-start"),
        pytest.param(
            "Valid from 15th May 2026 until 2026-08-01.",
            {"valid_from": "2026-05-15"},
            {"payee_authority"},
            id="future-ordinal-start",
        ),
        pytest.param(
            "Valid from the fifteenth of May 2026 until 2026-08-01.",
            {"valid_from": "2026-05-15"},
            {"payee_authority"},
            id="unsupported-start",
        ),
        pytest.param("Invoice dated 05/06/2026. Valid until 2026-08-01.", {}, set(), id="unrelated-date"),
        pytest.param(
            "Order from 05/06/2025. Authority valid from 2026-05-05 until 2026-08-01.",
            {"valid_from": "2026-05-05"},
            set(),
            id="unrelated-order-date",
        ),
        pytest.param("Details on file from 05/06/2025. Valid until 2026-08-01.", {}, set(), id="unrelated-phone-date"),
        pytest.param("Authority from 05/06/2026 until 2026-08-01.", {}, {"payee_authority"}, id="authority-start"),
        pytest.param(
            "Valid from next spring until 2026-08-01.",
            {"unclear_validity": "next spring"},
            {"payee_authority"},
            id="unresolved-start",
        ),
    ],
)
def test_ambiguous_start_cannot_fall_back_to_the_callback_date(period, values, expected):
    facts = _case(_invoice(), _with_validity_text(_callback(), period, **values))

    result = reasons(facts)

    assert result == expected


@pytest.mark.parametrize(
    ("period", "end", "expected"),
    [
        pytest.param("Valid until 05/06/2026.", None, {"payee_authority"}, id="ambiguous-end"),
        pytest.param("Valid from 2026-05-01 until 05/06/2026.", None, {"payee_authority"}, id="ambiguous-range-end"),
        pytest.param("Valid until 1st May 2026.", "2026-05-01", {"payee_authority"}, id="expired-ordinal"),
        pytest.param("Valid until May 21st, 2026.", "2026-05-21", set(), id="active-ordinal"),
        pytest.param("Valid until the first of May 2026.", "2026-05-01", {"payee_authority"}, id="unsupported-end"),
        pytest.param("No expiry date stated.", None, set(), id="absent-end"),
    ],
)
def test_2025_letter_exception_requires_an_absent_end_date(period, end, expected):
    letter = _document(
        "LETTER",
        "supplier_letter",
        accounts=(ACCOUNT,),
        made_by="supplier",
        made_on="2026-05-05",
        signed=True,
        supplier_letterhead=True,
        result="confirmed",
        valid_until=end,
    )
    facts = _case(_invoice(), _with_validity_text(letter, period), review=EARLIER)

    result = reasons(facts)

    assert result == expected


@pytest.mark.parametrize(
    ("printed", "currency", "expected"),
    [
        pytest.param("$1,250.00", "$", ["invoice_amount_mismatch"], id="dollar"),
        pytest.param("US$1,250.00", "US$", ["invoice_amount_mismatch"], id="us-dollar"),
        pytest.param("USD 1,250.00", "USD", ["invoice_amount_mismatch"], id="code"),
        pytest.param("USD1,250.00", "USD", ["invoice_amount_mismatch"], id="attached-code"),
        pytest.param("USD1,250.001", "USD", [], id="partial-total"),
        pytest.param("USD11,250.00", "USD", [], id="partial-digits"),
        pytest.param("€1,250.00", "€", ["invoice_currency_mismatch"], id="euro"),
        pytest.param("CA$1,250.00", "$", [], id="incomplete-symbol"),
        pytest.param("1,250.00", "$", [], id="missing-symbol"),
    ],
)
def test_quoted_currency_adjacent_to_total_preserves_the_invoice_note(printed, currency, expected):
    text = f"Supplier invoice {INVOICE}. Total due {printed}. Pay into {ACCOUNT}."
    invoice = _checked_document(_invoice(ACCOUNT), text, invoice_amount="1,250.00", invoice_currency=currency)
    facts = _case(invoice)

    result = decision(facts)

    assert [flag.code for flag in result.flags] == expected


@pytest.mark.parametrize("issuer", ["payee", "customer"])
def test_an_invoice_issued_by_the_recipient_or_customer_cannot_prove_supplier_authority(issuer):
    document = _document("INV", "invoice", made_by=issuer, accounts=(ACCOUNT,))
    facts = _case(document, _customer())

    result = reasons(facts)

    assert result == {"payee_authority"}


def test_confirmation_from_another_source_cannot_establish_authority():
    callback = _callback()
    wrong_source = callback.source.model_copy(update={"record_id": "OTHER"})
    facts = _case(_invoice(), callback.model_copy(update={"source": wrong_source}))

    result = decision(facts)

    assert ("document_unreadable", "CALL") in [(item.code, item.subject_id) for item in result.failed_checks]
