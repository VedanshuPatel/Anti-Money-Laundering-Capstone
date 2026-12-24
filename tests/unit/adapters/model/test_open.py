"""Building the model client from the run settings and the environment."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.open import open_model_client
from aml_agent.contracts import ConfigInvalid
from tests.unit.adapters.model._platform import PROBE

FOUNDRY = {"ANTHROPIC_FOUNDRY_RESOURCE": "test", "ANTHROPIC_FOUNDRY_API_KEY": "key-for-test"}
AWS = {"AWS_REGION": "us-east-1"}


def _open(environ, primary=("foundry", "claude-test"), fallback=("bedrock", "us.model-test")):
    return open_model_client(
        primary, fallback, environ=environ, probe_call=PROBE, clock=FakeClock(), breaker_failures=5, probe_seconds=30
    )


async def test_open_primary_comes_first():
    async with _open(FOUNDRY | AWS) as client:
        names = [breaker.name for breaker in client.breakers]

    assert names == ["foundry", "bedrock"]


@pytest.mark.parametrize("name", [*FOUNDRY, *AWS])
async def test_open_missing_variable_is_named(name):
    environ = {key: value for key, value in (FOUNDRY | AWS).items() if key != name}

    with pytest.raises(ConfigInvalid, match=name):
        async with _open(environ):
            pass


async def test_open_unknown_platform_is_an_error():
    with pytest.raises(ConfigInvalid, match="elsewhere"):
        async with _open(FOUNDRY | AWS, primary=("elsewhere", "m")):
            pass


async def test_open_passes_default_effort_to_primary_and_fallback_clients():
    async with open_model_client(
        ("bedrock", "global.moonshotai.kimi-k3.1"),
        ("foundry", "claude-sonnet-5-6"),
        primary_effort="max",
        fallback_effort="xhigh",
        environ=FOUNDRY | AWS,
        probe_call=PROBE,
        clock=FakeClock(),
        breaker_failures=5,
        probe_seconds=30,
    ) as client:
        efforts = [platform.default_effort for platform in client.platforms]

    assert efforts == ["max", "xhigh"]
