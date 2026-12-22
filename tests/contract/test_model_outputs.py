"""No model can output a disposition or reason codes (plan §3, docs/contracts.md section 1)."""

import pytest

from aml_agent.contracts import Contract
from tests.contract._schema import forbidden_fields, model_outputs

OUTPUTS = model_outputs()


class _PlantedDisposition(Contract):
    disposition: str


class _PlantedReasons(Contract):
    reasons: list[str]


class _NestsPlantedReasons(Contract):
    inner: _PlantedReasons


# ---------- the walker itself ----------
def test_forbidden_fields_finds_a_planted_disposition():
    assert forbidden_fields(_PlantedDisposition) == ["disposition"]


def test_forbidden_fields_finds_reasons_in_a_nested_model():
    assert forbidden_fields(_NestsPlantedReasons) == ["reasons"]


# ---------- every model output ----------
def test_model_outputs_include_the_reading_and_review_shapes():
    expected = {"ActivityJudgment", "ArticleReading", "DocReading", "PolicyReview"}

    assert expected - {cls.__name__ for cls in OUTPUTS} == set()


@pytest.mark.parametrize("output", OUTPUTS, ids=lambda cls: cls.__name__)
def test_model_output_has_no_disposition_or_reasons_field(output):
    assert forbidden_fields(output) == []
