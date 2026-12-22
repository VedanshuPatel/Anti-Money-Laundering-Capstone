from pathlib import Path

from aml_agent.contracts import DocReading
from aml_agent.prompts.registry import PromptRegistry

PROMPT_DIR = Path(__file__).resolve().parents[3] / "config" / "prompts"


def test_document_facts_returns_doc_reading():
    registry = PromptRegistry(PROMPT_DIR)

    definition = registry.load("document_facts")

    assert definition.output_model is DocReading
