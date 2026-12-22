from hashlib import sha256
from pathlib import Path

from aml_agent.contracts import Prompt


def test_registry_loads_prompt_definition(prompt_file: Path):
    from aml_agent.prompts.registry import PromptRegistry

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
