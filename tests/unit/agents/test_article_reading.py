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
