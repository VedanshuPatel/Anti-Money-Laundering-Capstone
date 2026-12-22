import pytest

from aml_agent.contracts import DocReading


@pytest.mark.parametrize("quote", ["A bank checked the number.", "Bank", "   "], ids=["invented", "short", "blank"])
def test_check_reading_discards_unsupported_field(empty_reading: DocReading, quote: str):
    from aml_agent.guardrails.document_evidence import check_reading

    raw = empty_reading.model_dump()
    raw["made_by"] = {"value": "bank", "quote": quote}

    checked = check_reading(DocReading.model_validate(raw), "Bank operations    called the supplier.")

    assert checked.made_by == empty_reading.made_by


@pytest.mark.parametrize("field", ["invoice_numbers", "account_numbers"])
def test_check_reading_keeps_only_identifiers_in_their_own_quote(empty_reading: DocReading, field: str):
    from aml_agent.guardrails.document_evidence import check_reading

    text = "Reference AX-199 and AX-1234 appear here. Reference AX-147 is separate."
    quote = "Reference AX-199 and AX-1234 appear here."
    raw = empty_reading.model_dump()
    raw[field] = [{"value": value, "quote": quote} for value in ("AX-199", "AX-123", "AX-147", "AX-19", "")]

    checked = check_reading(DocReading.model_validate(raw), text)

    assert [item.value for item in getattr(checked, field)] == ["AX-199"]
