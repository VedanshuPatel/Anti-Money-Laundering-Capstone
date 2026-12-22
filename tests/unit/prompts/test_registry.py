from hashlib import sha256
from pathlib import Path

import pytest

from aml_agent.contracts import ConfigInvalid, Prompt
from aml_agent.prompts.registry import PromptRegistry


def test_registry_loads_prompt_definition(prompt_file: Path):
    registry = PromptRegistry(prompt_file.parent)
    digest = sha256(prompt_file.read_bytes()).hexdigest()

    definition = registry.load("document_example")

    assert definition.prompt == Prompt(
        prompt_id="document_example",
        version="1.2.3",
        prompt_hash=digest,
        instructions="Extract the document facts.",
        parameters={"max_tokens": 512},
    )


def test_registry_unknown_id_raises_typed_error(prompt_file: Path):
    registry = PromptRegistry(prompt_file.parent)

    with pytest.raises(ConfigInvalid, match="Unknown prompt"):
        registry.load("missing")


def test_registry_returns_owner(prompt_file: Path):
    registry = PromptRegistry(prompt_file.parent)

    definition = registry.load("document_example")

    assert definition.owner == "Jihyung"


def test_registry_returns_allowed_fields(prompt_file: Path):
    registry = PromptRegistry(prompt_file.parent)

    definition = registry.load("document_example")

    assert definition.allowed_fields == ("document_text", "payment_date")
