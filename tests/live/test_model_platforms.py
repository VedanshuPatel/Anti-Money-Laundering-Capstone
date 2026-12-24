"""Both real model platforms answer (ADR 0006, live tier). Every input here is invented.

Run it with `uv run --env-file .env pytest -m live tests/live/test_model_platforms.py`.
"""

import json
import os
from pathlib import Path

import pytest

from aml_agent import contracts
from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.open import open_model_client
from aml_agent.contracts import DataBlock, ModelCall, ModelCallContext, ModelOutput, Prompt, UntrustedText
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.runtime.config import load_run_settings

pytestmark = pytest.mark.live

CONFIG = Path(__file__).resolve().parents[2] / "config"
OUTPUTS = [
    model
    for model in vars(contracts).values()
    if isinstance(model, type) and issubclass(model, ModelOutput) and model is not ModelOutput
]
CONTEXT = ModelCallContext(alert_id="none", step="live", agent="live")
INVOICE = "Invoice AX-2207 from Lowmere Tools Ltd. Please pay 1,200.00 US dollars to account QTX-5530187."


def _call(prompt, output_model, **data):
    blocks = tuple(
        DataBlock(label=label, content=UntrustedText(text=text, source_id="LIVE-1")) for label, text in data.items()
    )
    return ModelCall(prompt=prompt, data=blocks, output_model=output_model, context=CONTEXT)


@pytest.fixture(params=["primary", "fallback"])
async def platform(request):
    if "ANTHROPIC_FOUNDRY_API_KEY" not in os.environ and "CI" not in os.environ:
        pytest.skip("no model credentials in the environment")
    settings = load_run_settings(CONFIG / "run.toml", os.environ)
    preflight = PromptRegistry(CONFIG / "prompts").load("preflight")
    async with open_model_client(
        (settings.llm.primary.platform, settings.llm.primary.model),
        (settings.llm.fallback.platform, settings.llm.fallback.model),
        primary_effort=settings.llm.primary.effort,
        fallback_effort=settings.llm.fallback.effort,
        environ=os.environ,
        probe_call=_call(preflight.prompt, preflight.output_model),
        clock=FakeClock(),
        breaker_failures=settings.breaker.failures,
        probe_seconds=settings.breaker.probe_seconds,
    ) as client:
        yield client.platforms[0 if request.param == "primary" else 1]


async def test_platform_answers_the_preflight_prompt(platform):
    preflight = PromptRegistry(CONFIG / "prompts").load("preflight")

    result = await platform.attempt(_call(preflight.prompt, preflight.output_model))

    assert result.parsed.ready is True


@pytest.mark.parametrize("output_model", OUTPUTS, ids=lambda model: model.__name__)
async def test_platform_accepts_every_output_schema(platform, output_model):
    instructions = "Fill in the supplied structure about the text. Use null or an empty list for what it doesn't say."
    prompt = Prompt(prompt_id="live", version="1", prompt_hash="0" * 64, instructions=instructions, parameters={})

    reply = await platform.send(_call(prompt, output_model, text=INVOICE))

    assert sorted(json.loads(reply.text)) == sorted(output_model.model_fields)


async def test_platform_reads_an_account_number_from_a_document(platform):
    definition = PromptRegistry(CONFIG / "prompts").load("document_facts")
    call = _call(
        definition.prompt,
        definition.output_model,
        document_text=INVOICE,
        credited_account="QTX-5530187",
        payment_date="2026-08-01",
        policy_reference="Read the document for facts.",
    )

    result = await platform.attempt(call)

    assert "QTX-5530187" in [item.value for item in result.parsed.account_numbers]
