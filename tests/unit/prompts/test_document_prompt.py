import tomllib
from pathlib import Path

import pytest

from aml_agent.contracts import ConfigInvalid, DocReading
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.policy._config import TABLE

PROMPT_DIR = Path(__file__).resolve().parents[3] / "config" / "prompts"


def test_funnel_activity_explains_which_senders_were_counted():
    registry = PromptRegistry(PROMPT_DIR)

    prompt = registry.load("funnel_activity").prompt

    assert "individuals unrelated to the customer" in " ".join(prompt.instructions.split())


def test_funnel_activity_states_the_reviewed_time_limit():
    days = TABLE.editions["POL-ALERT-2026"].values["funnel_span_days"].value
    registry = PromptRegistry(PROMPT_DIR)

    prompt = registry.load("funnel_activity").prompt

    assert f"at most {days} days" in " ".join(prompt.instructions.split())


def test_document_facts_returns_doc_reading():
    registry = PromptRegistry(PROMPT_DIR)

    definition = registry.load("document_facts")

    assert definition.output_model is DocReading


@pytest.mark.parametrize("prompt_id", ["document_facts", "document_second_read"], ids=["first", "second"])
def test_document_prompt_requires_a_verbatim_confirmer(prompt_id: str):
    registry = PromptRegistry(PROMPT_DIR)

    prompt = registry.load(prompt_id).prompt

    assert "Copy confirmed_by verbatim from its own quote" in " ".join(prompt.instructions.split())


@pytest.mark.parametrize("prompt_id", ["document_facts", "document_second_read"], ids=["first", "second"])
def test_document_prompt_restricts_stated_purpose_to_outgoing_payment(prompt_id: str):
    registry = PromptRegistry(PROMPT_DIR)

    instructions = " ".join(registry.load(prompt_id).prompt.instructions.split())

    assert all(term in instructions for term in ("outgoing payment", "incoming receipt"))


@pytest.mark.parametrize("prompt_id", ["document_facts", "document_second_read"], ids=["first", "second"])
def test_document_prompt_restricts_other_purpose_to_explicit_non_invoice_purpose(prompt_id: str):
    registry = PromptRegistry(PROMPT_DIR)

    instructions = " ".join(registry.load(prompt_id).prompt.instructions.split())

    assert all(term in instructions for term in ("specific non-invoice purpose", "Leave stated_purpose unstated"))


@pytest.mark.parametrize("prompt_id", ["document_facts", "document_second_read"], ids=["first", "second"])
def test_document_prompt_treats_supplier_bank_detail_change_as_supplier_invoice(prompt_id: str):
    registry = PromptRegistry(PROMPT_DIR)

    instructions = " ".join(registry.load(prompt_id).prompt.instructions.split())

    assert ("changed bank account" in instructions, "updated bank details" in instructions) == (True, False)


@pytest.mark.parametrize("prompt_id", ["document_facts", "document_second_read"], ids=["first", "second"])
def test_document_prompt_leaves_authority_result_unstated_for_other_documents(prompt_id: str):
    registry = PromptRegistry(PROMPT_DIR)

    instructions = " ".join(registry.load(prompt_id).prompt.instructions.split())

    assert "callback_record or supplier_letter" in instructions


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
