import os
from pathlib import Path
from typing import Any

import pytest
from anthropic import AsyncAnthropicFoundry

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.bedrock import BedrockModelClient, bedrock_runtime
from aml_agent.adapters.model.foundry import FoundryModelClient
from aml_agent.contracts import ModelCallContext
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.runtime.config import LlmPlatform, RunSettings, load_run_settings

CONFIG = Path(__file__).resolve().parents[2] / "config"


def resolve_recording_target(settings: RunSettings, deployment: str | None) -> tuple[LlmPlatform, str, str | None]:
    """Match a requested model to its configured platform, defaulting to Foundry when unset."""
    choices = (settings.llm.primary, settings.llm.fallback)
    if deployment is not None:
        for choice in choices:
            if choice.model == deployment:
                return choice.platform, choice.model, choice.effort
    foundry = next((choice for choice in choices if choice.platform is LlmPlatform.FOUNDRY), None)
    if deployment is None:
        choice = foundry or settings.llm.primary
        return choice.platform, choice.model, choice.effort
    return LlmPlatform.FOUNDRY, deployment, foundry.effort if foundry is not None else None


@pytest.fixture
def recording_deployment():
    return os.environ.get("FOUNDRY_MODEL")


@pytest.fixture
async def recording_model(recording_deployment):
    settings = load_run_settings(CONFIG / "run.toml", {"AML_RUN__NAME": "prompt-recordings"})
    platform, model_name, effort = resolve_recording_target(settings, recording_deployment)
    probe = assemble_call(
        PromptRegistry(CONFIG / "prompts").load("preflight"),
        {},
        ModelCallContext(alert_id="none", step="live", agent="live"),
    )
    shared: dict[str, Any] = {
        "probe_call": probe,
        "clock": FakeClock(),
        "breaker_failures": settings.breaker.failures,
        "probe_seconds": settings.breaker.probe_seconds,
        "default_effort": effort,
    }
    if platform is LlmPlatform.BEDROCK:
        has_auth = bool(
            os.environ.get("AWS_BEARER_TOKEN_BEDROCK")
            or os.environ.get("AWS_ACCESS_KEY_ID")
            or os.environ.get("AWS_PROFILE")
        )
        if not os.environ.get("AWS_REGION") or not has_auth:
            pytest.skip("Bedrock credentials are required to record the prompts")
        sdk = bedrock_runtime(os.environ["AWS_REGION"])
        bedrock = BedrockModelClient(sdk, model_name, **shared)
        try:
            yield bedrock
        finally:
            await bedrock.breaker.aclose()
            sdk.close()
        return

    if not os.environ.get("ANTHROPIC_FOUNDRY_API_KEY") or not os.environ.get("ANTHROPIC_FOUNDRY_RESOURCE"):
        pytest.skip("Foundry credentials are required to record the prompts")
    async with AsyncAnthropicFoundry(
        resource=os.environ["ANTHROPIC_FOUNDRY_RESOURCE"], api_key=os.environ["ANTHROPIC_FOUNDRY_API_KEY"]
    ) as foundry_sdk:
        foundry = FoundryModelClient(foundry_sdk, model_name, **shared)
        try:
            yield foundry
        finally:
            await foundry.breaker.aclose()
