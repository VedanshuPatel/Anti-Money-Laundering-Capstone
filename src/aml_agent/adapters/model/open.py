"""Build the model client a run uses. Credentials come from the environment only, never from a file we read."""

from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from anthropic import AsyncAnthropicFoundry

from aml_agent.adapters.model.bedrock import BedrockModelClient, bedrock_runtime
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.adapters.model.foundry import FoundryModelClient
from aml_agent.adapters.model.platform import PlatformModelClient
from aml_agent.contracts import ConfigInvalid, ModelCall
from aml_agent.ports import Clock


@asynccontextmanager
async def open_model_client(
    primary: tuple[str, str],
    fallback: tuple[str, str],
    *,
    environ: Mapping[str, str],
    probe_call: ModelCall[Any],
    clock: Clock,
    breaker_failures: int,
    probe_seconds: float,
    primary_effort: str | None = None,
    fallback_effort: str | None = None,
) -> AsyncIterator[FailoverModelClient]:
    """`primary` and `fallback` are each a platform and a model. Closes both and stops their probes at the end."""

    def variable(name: str) -> str:
        value = environ.get(name, "").strip()
        if not value:
            raise ConfigInvalid(f"the environment variable {name} is not set")
        return value

    async with AsyncExitStack() as stack:

        def build(platform: str, model: str, effort: str | None) -> PlatformModelClient:
            shared: dict[str, Any] = {
                "probe_call": probe_call,
                "clock": clock,
                "breaker_failures": breaker_failures,
                "probe_seconds": probe_seconds,
                "default_effort": effort,
            }
            client: PlatformModelClient
            if platform == "foundry":
                foundry = AsyncAnthropicFoundry(
                    resource=variable("ANTHROPIC_FOUNDRY_RESOURCE"), api_key=variable("ANTHROPIC_FOUNDRY_API_KEY")
                )
                stack.push_async_callback(foundry.close)
                client = FoundryModelClient(foundry, model, **shared)
            elif platform == "bedrock":
                bedrock = bedrock_runtime(variable("AWS_REGION"))
                stack.callback(bedrock.close)
                client = BedrockModelClient(bedrock, model, **shared)
            else:
                raise ConfigInvalid(f"unknown model platform {platform}")
            stack.push_async_callback(client.breaker.aclose)
            return client

        yield FailoverModelClient(build(*primary, primary_effort), build(*fallback, fallback_effort), clock=clock)
