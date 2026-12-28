"""Model inputs and evidence requirements for one article."""

from pathlib import Path

import pytest

from aml_agent.contracts import ArticleReading
from aml_agent.prompts.registry import PromptRegistry

PROMPTS = Path(__file__).resolve().parents[3] / "config/prompts"


@pytest.mark.parametrize("prompt_id", ["article_facts", "article_second_read"])
def test_article_prompt_allows_only_a_single_article_and_policy(prompt_id):
    registry = PromptRegistry(PROMPTS)

    definition = registry.load(prompt_id)

    assert (definition.output_model, definition.allowed_fields) == (
        ArticleReading,
        ("headline", "article_text", "policy_reference"),
    )


@pytest.mark.parametrize(
    ("field", "value", "quote", "supported"),
    [
        pytest.param("age", 35, "Arlo Jay, 35, of Erie", True, id="age"),
        pytest.param("age", 5, "Arlo Jay, 35, of Erie", False, id="age-fragment"),
        pytest.param("subject_name", "Arlo Jay", "Arlo Jay, 35", False, id="too-short"),
        pytest.param("status", "charged", "Arlo Jay charged with bribery", True, id="headline"),
        pytest.param("status", "charged", "charged with bribery Arlo Jay", False, id="spliced"),
        pytest.param("offence", "bribery", "Arlo Jay charged with bribery", True, id="category"),
        pytest.param("offence", "bribery", "Arlo Jay took a kickback", False, id="category-without-evidence"),
        pytest.param("allegation", "fraud", "Arlo Jay charged with bribery", False, id="invented-offence"),
        pytest.param("city", "Erie", "Arlo Jay, 35, of Erie", True, id="verbatim-city"),
        pytest.param("uncovered_charges", "arson", "Arlo Jay charged with bribery", False, id="invented-charge"),
        pytest.param("named_associates", "Sun Ltd", "Arlo Jay, 35, of Erie", False, id="invented-associate"),
    ],
)
def test_check_article_requires_evidence_in_one_source_field(field, value, quote, supported):
    from aml_agent.guardrails.article_evidence import check_article

    article, reading = _source(field, value, quote)

    checked = check_article(reading, article)

    assert (getattr(checked, field) == getattr(reading, field)) is supported


def _source(field, value, quote):
    from aml_agent.contracts import Article

    article = Article.model_validate(
        {
            "article_id": "N",
            "published": "2026-02-10",
            "headline": "Arlo Jay charged with bribery",
            "text": "Arlo Jay, 35, of Erie was taken into custody.",
        }
    )
    facts = {key: {"value": None, "quote": None} for key in ArticleReading.model_fields}
    facts["named_associates"] = facts["uncovered_charges"] = []
    item = {"value": value, "quote": quote}
    facts[field] = [item] if field in ("named_associates", "uncovered_charges") else item
    return article, ArticleReading.model_validate(facts)
