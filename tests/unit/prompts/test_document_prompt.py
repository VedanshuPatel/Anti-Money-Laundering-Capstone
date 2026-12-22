import tomllib
from pathlib import Path

import pytest

from aml_agent.contracts import ConfigInvalid, DocReading
from aml_agent.prompts.registry import PromptRegistry

PROMPT_DIR = Path(__file__).resolve().parents[3] / "config" / "prompts"


def test_document_facts_returns_doc_reading():
    registry = PromptRegistry(PROMPT_DIR)

    definition = registry.load("document_facts")

    assert definition.output_model is DocReading


def test_document_second_read_appends_an_independent_check_to_the_full_extraction_rules():
    registry = PromptRegistry(PROMPT_DIR)
    first = registry.load("document_facts").prompt.instructions
    extra = tomllib.loads((PROMPT_DIR / "document_second_read.toml").read_text(encoding="utf-8"))["text"]

    second = registry.load("document_second_read").prompt.instructions

    assert second == first + "\n" + extra


def test_document_second_read_rejects_a_change_to_the_locked_base(tmp_path: Path):
    second = "document_second_read.toml"
    (tmp_path / second).write_bytes((PROMPT_DIR / second).read_bytes())
    base = "document_facts.toml"
    (tmp_path / base).write_bytes((PROMPT_DIR / base).read_bytes() + b"max_tokens = 512\n")
    registry = PromptRegistry(tmp_path)

    with pytest.raises(ConfigInvalid, match="document_facts"):
        registry.load("document_second_read")
