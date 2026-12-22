import pytest

from aml_agent.contracts import DocReading
from aml_agent.guardrails.document_evidence import check_reading, contains_identifier


@pytest.mark.parametrize(
    ("text", "account", "found"),
    [
        pytest.param("• EXT-8493001", "EXT-8493001", True, id="bullet"),
        pytest.param("* EXT-8493001", "EXT-8493001", True, id="markdown-list"),
        pytest.param("**EXT-8493001**", "EXT-8493001", True, id="markdown-bold"),
        pytest.param("• 8493001", "8493001", True, id="numeric-list-item"),
        pytest.param("****4821", "4821", False, id="masked-with-stars"),
        pytest.param("****12-3456", "12-3456", False, id="masked-with-hyphens"),
        pytest.param("••••12 3456", "12 3456", False, id="masked-with-spaces"),
        pytest.param("* 12-3456", "12-3456", True, id="grouped-list-item"),
        pytest.param("••••4821", "4821", False, id="masked-with-bullets"),
    ],
)
def test_contains_identifier_distinguishes_formatting_from_masked_digits(text: str, account: str, found: bool):
    assert contains_identifier(text, account) is found


@pytest.mark.parametrize("quote", ["A bank checked the number.", "Bank", "   "], ids=["invented", "short", "blank"])
def test_check_reading_discards_unsupported_field(empty_reading: DocReading, quote: str):
    raw = empty_reading.model_dump()
    raw["made_by"] = {"value": "bank", "quote": quote}

    checked = check_reading(DocReading.model_validate(raw), "Bank operations    called the supplier.")

    assert checked.made_by == empty_reading.made_by


@pytest.mark.parametrize("field", ["invoice_numbers", "account_numbers"])
def test_check_reading_keeps_only_identifiers_in_their_own_quote(empty_reading: DocReading, field: str):
    text = "Reference AX-199 and AX-1234 appear here. Reference AX-147 is separate."
    quote = "Reference AX-199 and AX-1234 appear here."
    raw = empty_reading.model_dump()
    raw[field] = [{"value": value, "quote": quote} for value in ("AX-199", "AX-123", "AX-147", "AX-19", "")]

    checked = check_reading(DocReading.model_validate(raw), text)

    assert [item.value for item in getattr(checked, field)] == ["AX-199"]


@pytest.mark.parametrize("field", ["made_on", "valid_from", "valid_until"])
@pytest.mark.parametrize(
    ("written", "supported"),
    [
        pytest.param("2026-05-06", True, id="iso"),
        pytest.param("6 May 2026", True, id="named-month"),
        pytest.param("6th May 2026", True, id="day-first-ordinal"),
        pytest.param("May 6th, 2026", True, id="month-first-ordinal"),
        pytest.param("6st May 2026", False, id="malformed-ordinal"),
        pytest.param("05/06/2026", False, id="ambiguous"),
        pytest.param("2026-06-05", False, id="different-date"),
    ],
)
def test_check_reading_verifies_date_in_own_quote(empty_reading: DocReading, field: str, written: str, supported: bool):
    quote = f"Record date is {written}."
    raw = empty_reading.model_dump()
    raw[field] = {"value": "2026-05-06", "quote": quote}
    reading = DocReading.model_validate(raw)
    expected = getattr(reading if supported else empty_reading, field)

    checked = check_reading(reading, quote + " Another record is dated 2026-05-06.")

    assert getattr(checked, field) == expected


@pytest.mark.parametrize("field", ["valid_from", "valid_until"])
def test_rejected_validity_date_preserves_the_source_wording(empty_reading: DocReading, field: str):
    wording = "Validity boundary on the first of May 2026."
    data = empty_reading.model_dump()
    data[field] = {"value": "2026-05-01", "quote": wording}

    checked = check_reading(DocReading.model_validate(data), wording)

    assert (getattr(checked, field).value, checked.unclear_validity.value, checked.unclear_validity.quote) == (
        None,
        wording,
        wording,
    )


@pytest.mark.parametrize("quote", ["15th May", "An expiry quote missing from the source."])
def test_unverified_boundary_cannot_leave_an_unconditional_confirmation(empty_reading: DocReading, quote: str):
    text = "The supplier confirmed collection, subject to expiry on 15th May."
    data = empty_reading.model_dump()
    data["result"] = {"value": "confirmed", "quote": text}
    data["valid_until"] = {"value": "2026-05-15", "quote": quote}

    checked = check_reading(DocReading.model_validate(data), text)

    assert (checked.result.value, checked.unclear_validity.quote) == (None, None)


def test_check_reading_requires_named_confirmer_in_quote(empty_reading: DocReading):
    text = "Director Nia Chen confirmed the appointment."
    raw = empty_reading.model_dump()
    raw["confirmed_by"] = {"value": "Ann Li", "quote": text}

    checked = check_reading(DocReading.model_validate(raw), text)

    assert checked.confirmed_by == empty_reading.confirmed_by


@pytest.mark.parametrize("fragment", ["ending 4821", "****4821", "****-4821", "ending in 4821"])
def test_check_reading_discards_masked_suffix(empty_reading: DocReading, fragment: str):
    quote = f"Send the funds to the account {fragment}."
    raw = empty_reading.model_dump()
    raw["account_numbers"] = [{"value": "4821", "quote": quote}]

    checked = check_reading(DocReading.model_validate(raw), quote)

    assert checked.account_numbers == ()


def test_check_reading_keeps_explicit_end_date(empty_reading: DocReading):
    text = "Authority for the period ending 2026-10-01."
    raw = empty_reading.model_dump()
    raw["valid_until"] = {"value": "2026-10-01", "quote": text}
    reading = DocReading.model_validate(raw)

    checked = check_reading(reading, text)

    assert checked.valid_until == reading.valid_until


@pytest.mark.parametrize(
    ("text", "account"),
    [
        ("Pay account NMB-2 03.", "NMB-2"),
        ("Pay account NMB-2 03-45.", "NMB-2"),
        ("Pay account ****12-3456.", "123456"),
        ("Pay account ••••12 3456.", "123456"),
        ("Pay account 1234 5678.", "5678"),
    ],
)
def test_account_search_rejects_one_group_from_a_longer_number(text, account):
    from aml_agent.guardrails.document_evidence import contains_account

    assert not contains_account(text, account)
