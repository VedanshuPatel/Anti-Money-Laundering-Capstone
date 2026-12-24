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


def test_registry_rejects_a_path_as_a_prompt_name(tmp_path: Path):
    registry = PromptRegistry(tmp_path)

    with pytest.raises(ConfigInvalid, match="Invalid prompt ID"):
        registry.load("../writer")


@pytest.mark.parametrize(
    ("original", "replacement", "error"),
    [
        pytest.param("1.2.3", "1.2", "Invalid prompt:", id="invalid-version"),
        pytest.param("document_example", "other", "does not match filename", id="wrong-id"),
        pytest.param("DocReading", "Unknown", "Invalid output model", id="unknown-model"),
        pytest.param("DocReading", "Prompt", "Invalid output model", id="input-contract"),
        pytest.param("DocReading", "ModelOutput", "Invalid output model", id="base-class"),
    ],
)
def test_registry_rejects_an_incompatible_file(prompt_file: Path, original: str, replacement: str, error: str):
    prompt_file.write_text(prompt_file.read_text().replace(original, replacement))
    registry = PromptRegistry(prompt_file.parent)

    with pytest.raises(ConfigInvalid, match=error):
        registry.load("document_example")


def test_registry_rejects_incompatible_base_fields_even_when_the_hash_matches(prompt_file: Path):
    digest = sha256(prompt_file.read_bytes()).hexdigest()
    base = f'base = {{ id = "document_example", sha256 = "{digest}" }}\n'
    child = prompt_file.read_text().replace("document_example", "second_read").replace("payment_date", "other")
    (prompt_file.parent / "second_read.toml").write_text(base + child)
    registry = PromptRegistry(prompt_file.parent)

    with pytest.raises(ConfigInvalid, match="Incompatible base prompt"):
        registry.load("second_read")
