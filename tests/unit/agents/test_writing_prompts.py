"""BP-09 exposes only the review and prose contracts to the model."""

import pytest
from pydantic import ValidationError

from aml_agent.prompts.registry import PromptRegistry
from tests.unit.policy._config import CONFIG, RULINGS

PROMPTS = PromptRegistry(CONFIG / "prompts")


@pytest.mark.parametrize(
    ("prompt", "contract", "fields"),
    [
        pytest.param("policy_review", "PolicyReview", ("checks", "gaps"), id="review"),
        pytest.param(
            "case_writer",
            "CaseProse",
            ("reasoning", "innocent_explanation", "assumptions", "next_check", "follow_ups"),
            id="prose",
        ),
    ],
)
def test_writing_prompt_has_only_its_assigned_fields(prompt, contract, fields):
    output = PROMPTS.load(prompt).output_model

    assert (output.__name__, tuple(output.model_fields)) == (contract, fields)


def test_writer_prompt_uses_the_requested_checks_to_define_screening_scope():
    scope_fields = ("ownership.party_requests", "checks")

    instructions = PROMPTS.load("case_writer").prompt.instructions

    assert all(field in instructions for field in scope_fields)


def test_writer_prompt_sets_a_shared_length_target_for_the_three_narrative_fields():
    prompt = PROMPTS.load("case_writer").prompt

    instructions = " ".join(prompt.instructions.split())

    assert "Aim for 150 words total across reasoning, innocent_explanation and next_check" in instructions


def test_writer_prompt_preserves_evidence_when_shortening_the_note():
    prompt = PROMPTS.load("case_writer").prompt

    instructions = " ".join(prompt.instructions.split())

    assert "Use full dates and only amounts and percentages given in the evidence." in instructions


@pytest.mark.parametrize("field", ["disposition", "reasons", "citations", "policy_ids"])
def test_prose_rejects_engine_fields(field):
    contract = PROMPTS.load("case_writer").output_model
    response = {
        "reasoning": "No match.",
        "innocent_explanation": "Routine payment.",
        "assumptions": "This assumes the invoice is genuine.",
        "next_check": "Verify the payment purpose.",
        "follow_ups": [],
        field: "injected",
    }

    with pytest.raises(ValidationError, match="extra_forbidden"):
        contract.model_validate(response)


def test_writing_rulings_record_the_review_scope_and_route():
    writing = RULINGS.writing

    assert (writing.review_scope.value, writing.routing_2025.value) == ("all_in_force", "use_2026_routes")
