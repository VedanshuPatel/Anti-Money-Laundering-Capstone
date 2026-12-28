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


async def test_live_platform_fixture_forwards_configured_efforts(monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    import tests.live.test_model_platforms as live_platforms

    captured: dict[str, object] = {}

    @asynccontextmanager
    async def spy_open(*_args, **kwargs):
        # Replace only open_model_client so the live fixture loads real run.toml settings offline.
        captured["primary_effort"] = kwargs.get("primary_effort")
        captured["fallback_effort"] = kwargs.get("fallback_effort")
        yield SimpleNamespace(platforms=("primary-client", "fallback-client"))

    monkeypatch.setenv("ANTHROPIC_FOUNDRY_API_KEY", "key-for-test")
    monkeypatch.setenv("AML_RUN__NAME", "live-test")
    monkeypatch.setattr(live_platforms, "open_model_client", spy_open)
    gen = live_platforms.platform.__wrapped__(SimpleNamespace(param="primary"))

    await anext(gen)
    await gen.aclose()

    assert (captured["primary_effort"], captured["fallback_effort"]) == ("max", "medium")


async def test_live_recording_model_uses_configured_foundry_model_even_when_bedrock_is_primary(monkeypatch):
    import tests.live.conftest as live_conftest

    class _FakeSdk:
        """Minimal async Foundry SDK stub so recording_model loads real run.toml without network."""

        def with_options(self, **_kwargs):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setenv("ANTHROPIC_FOUNDRY_RESOURCE", "res-for-test")
    monkeypatch.setenv("ANTHROPIC_FOUNDRY_API_KEY", "key-for-test")
    monkeypatch.setattr(live_conftest, "AsyncAnthropicFoundry", lambda **_kwargs: _FakeSdk())
    gen = live_conftest.recording_model.__wrapped__(None)

    model = await anext(gen)
    await gen.aclose()

    assert model.model == "claude-sonnet-5-6"
