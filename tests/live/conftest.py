import os
from pathlib import Path

import pytest
from anthropic import AsyncAnthropicFoundry

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.foundry import FoundryModelClient
from aml_agent.contracts import ModelCallContext
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.runtime.config import LlmPlatform, load_run_settings

CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture
def recording_deployment():
    return os.environ.get("FOUNDRY_MODEL")


@pytest.fixture
async def recording_model(recording_deployment):
    if not os.environ.get("ANTHROPIC_FOUNDRY_API_KEY"):
        pytest.skip("Foundry credentials are required to record the prompts")
    settings = load_run_settings(CONFIG / "run.toml", {"AML_RUN__NAME": "prompt-recordings"})
    probe = assemble_call(
        PromptRegistry(CONFIG / "prompts").load("preflight"),
        {},
        ModelCallContext(alert_id="none", step="live", agent="live"),
    )
    foundry_model = next(
        choice.model
        for choice in (settings.llm.primary, settings.llm.fallback)
        if choice.platform is LlmPlatform.FOUNDRY
    )
    async with AsyncAnthropicFoundry(
        resource=os.environ["ANTHROPIC_FOUNDRY_RESOURCE"], api_key=os.environ["ANTHROPIC_FOUNDRY_API_KEY"]
    ) as sdk:
        model = FoundryModelClient(
            sdk,
            recording_deployment or foundry_model,
            probe_call=probe,
            clock=FakeClock(),
            breaker_failures=settings.breaker.failures,
            probe_seconds=settings.breaker.probe_seconds,
        )
        try:
            yield model
        finally:
            await model.breaker.aclose()
