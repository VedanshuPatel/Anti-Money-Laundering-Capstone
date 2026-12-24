import pytest

from aml_agent.contracts import DocReading
from aml_agent.guardrails.document_evidence import check_reading, contains_identifier


@pytest.mark.parametrize(
    ("text", "account", "found"),
    [
        pytest.param("Account not supplied.", " - ", False, id="no-identifier"),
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


def _dated(empty: DocReading, quote: str) -> DocReading:
    return DocReading.model_validate({**empty.model_dump(), "made_on": {"value": "2026-03-18", "quote": quote}})


def test_check_reading_unbalanced_excerpt_keeps_the_source_punctuation(empty_reading: DocReading):
    text = "Filed by Finch (site 7, Riverside (East)) on 2026-03-18."
    reading = _dated(empty_reading, "(Riverside (East)) on 2026-03-18.")

    checked = check_reading(reading, text)

    assert checked.made_on == _dated(empty_reading, "Riverside (East)) on 2026-03-18.").made_on


@pytest.mark.parametrize(
    "quoted",
    ["on 2026-03-18.", "on   2026-03-18.", "2026-03-18"],
    ids=["14-characters", "short-after-spacing-repair", "date-only"],
)
def test_check_reading_short_date_uses_its_own_sentence(empty_reading: DocReading, quoted: str):
    text = "Earlier entry. Report sent on 2026-03-18. Filed later."

    checked = check_reading(_dated(empty_reading, quoted), text)

    assert checked.made_on == _dated(empty_reading, "Report sent on 2026-03-18.").made_on


@pytest.mark.parametrize("quote", ["sent 2026-03-18", "sent 2026-03-18."], ids=["15-characters", "16-characters"])
def test_check_reading_sufficient_quote_keeps_exact_boundaries(empty_reading: DocReading, quote: str):
    checked = check_reading(_dated(empty_reading, quote), "Report sent 2026-03-18.")

    assert checked.made_on.quote == quote


@pytest.mark.parametrize(
    ("quoted", "text"),
    [
        pytest.param("2026-03-18", "2026-03-18. A separate sentence follows.", id="sentence-too-short"),
        pytest.param("2026-03-18", "Signed 2026-03-18. Paid 2026-03-18.", id="ambiguous-context"),
        pytest.param("on 2026-03-18!", "Filed on 2026-03-18. Due on 2026-03-18?", id="ambiguous-after-restoration"),
        pytest.param("Issued on", "Issued on 2026-03-18.", id="date-outside-fragment"),
        pytest.param("Issued 2026-03-18", "Issued 2026-03-19.", id="different-digits"),
        pytest.param("Issued on 2026-03-18", "Issued only on 2026-03-18.", id="missing-word"),
    ],
)
def test_check_reading_does_not_guess_date_evidence(empty_reading: DocReading, quoted: str, text: str):
    checked = check_reading(_dated(empty_reading, quoted), text)

    assert checked.made_on == empty_reading.made_on


@pytest.mark.parametrize(
    ("field", "value", "fragment", "sentence"),
    [
        pytest.param("confirmed_by", "Ali Park", "Ali Park", "Ali Park confirmed by phone.", id="name"),
        pytest.param("invoice_amount", "31.50", "31.50", "The total is USD 31.50.", id="amount"),
        pytest.param("invoice_currency", "USD", "USD", "The total is USD 31.50.", id="currency"),
    ],
)
def test_check_reading_short_fact_retains_context_from_its_line(
    empty_reading: DocReading, field: str, value: str, fragment: str, sentence: str
):
    fields = {**empty_reading.model_dump(), field: {"value": value, "quote": fragment}}

    checked = check_reading(DocReading.model_validate(fields), f"Header\n{sentence}\nFooter")

    assert getattr(checked, field).quote == sentence


@pytest.mark.parametrize(
    ("field", "value", "quote", "text"),
    [
        pytest.param(
            "made_by",
            "bank",
            "the bank",
            "We were told the bank had checked these details.",
            id="hearsay-made-by",
        ),
        pytest.param("made_by", "bank", "Bank prepared", "Bank prepared this report.", id="short-attribution"),
        pytest.param(
            "result",
            "confirmed",
            "was confirmed",
            "The customer claimed it was confirmed yesterday.",
            id="short-result",
        ),
        pytest.param(
            "signed",
            True,
            "was signed",
            "The customer said the letter was signed earlier.",
            id="short-bool",
        ),
    ],
)
def test_check_reading_rejects_short_quote_for_role_and_judgment_fields(
    empty_reading: DocReading, field: str, value: object, quote: str, text: str
):
    fields = {**empty_reading.model_dump(), field: {"value": value, "quote": quote}}

    checked = check_reading(DocReading.model_validate(fields), text)

    assert getattr(checked, field) == getattr(empty_reading, field)


@pytest.mark.parametrize(
    ("field", "value", "quote"),
    [
        pytest.param("invoice_numbers", "F-03", "Bill F-03", id="short-invoice"),
        pytest.param("account_numbers", "AC-52", "credit AC-52", id="short-account"),
        pytest.param("account_numbers", "AC-52", "Bill F-03, credit  AC-52.", id="spacing-and-punctuation"),
    ],
)
def test_check_reading_identifier_uses_the_original_sentence(
    empty_reading: DocReading, field: str, value: str, quote: str
):
    fields = {**empty_reading.model_dump(), field: [{"value": value, "quote": quote}]}

    checked = check_reading(DocReading.model_validate(fields), "Bill F-03: credit AC-52.")

    assert getattr(checked, field)[0].quote == "Bill F-03: credit AC-52."


@pytest.mark.parametrize(
    ("value", "quote", "text"),
    [
        pytest.param("AC-52", "Bill F-03", "Bill F-03: credit AC-52.", id="account-only-in-added-context"),
        pytest.param("3219", "3219", "The account is ****3219.", id="masked"),
        pytest.param("AC-52", "AC-52", "Please credit AC-521.", id="partial-identifier"),
    ],
)
def test_check_reading_context_cannot_supply_a_missing_account(
    empty_reading: DocReading, value: str, quote: str, text: str
):
    fields = {**empty_reading.model_dump(), "account_numbers": [{"value": value, "quote": quote}]}

    checked = check_reading(DocReading.model_validate(fields), text)

    assert checked.account_numbers == ()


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


def test_missing_expiry_quote_cannot_erase_a_documented_denial(empty_reading: DocReading):
    text = "The supplier denied authority to collect this invoice."
    data = empty_reading.model_dump()
    data["result"] = {"value": "denied", "quote": text}
    data["valid_until"] = {"value": "2026-05-15", "quote": "No such sentence appears in the document."}
    reading = DocReading.model_validate(data)

    checked = check_reading(reading, text)

    assert checked.result == reading.result


def test_validity_scan_passes_an_unambiguous_date_to_find_the_next_ambiguous_one(empty_reading: DocReading):
    text = "Valid from 17/03/2026. Valid until 04/05/2026."

    checked = check_reading(empty_reading, text)

    assert checked.unclear_validity.value == "04/05/2026"


def test_account_search_rejects_an_empty_normalised_identifier():
    from aml_agent.guardrails.document_evidence import contains_account

    assert not contains_account("Invoice INV-214 was settled.", " - ")
