import pytest

from aml_agent.contracts import DocReading


@pytest.fixture
def empty_reading() -> DocReading:
    """A model response with every scalar unstated and both identifier lists empty."""
    fields = {name: {"value": None, "quote": None} for name in DocReading.model_fields}
    return DocReading.model_validate({**fields, "account_numbers": [], "invoice_numbers": []})
