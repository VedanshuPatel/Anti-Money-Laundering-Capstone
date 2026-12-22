import pytest

from aml_agent.contracts import DocReading


@pytest.mark.parametrize("quote", ["A bank checked the number.", "Bank", "   "], ids=["invented", "short", "blank"])
def test_check_reading_discards_unsupported_field(empty_reading: DocReading, quote: str):
    from aml_agent.guardrails.document_evidence import check_reading

    raw = empty_reading.model_dump()
    raw["made_by"] = {"value": "bank", "quote": quote}

    checked = check_reading(DocReading.model_validate(raw), "Bank operations    called the supplier.")

    assert checked.made_by == empty_reading.made_by
