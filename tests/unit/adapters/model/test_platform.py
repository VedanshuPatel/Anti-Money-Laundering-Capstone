"""One model platform: tries, breaker and validation (docs/contracts.md section 5.1)."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.contracts import ModelInvalidOutput, ModelRefused, ModelTruncated, ModelUnavailable
from aml_agent.resilience.breaker import BreakerState
from tests.contract.suites.samples import ACTIVITY, activity_call
from tests.unit.adapters.model._platform import ScriptedPlatform, failures


@pytest.fixture
def clock():
    return FakeClock()


async def test_platform_returns_the_validated_answer(clock):
    result = await ScriptedPlatform("bedrock", clock).complete(activity_call())

    assert result.parsed == ACTIVITY


async def test_platform_result_names_the_platform_and_model(clock):
    result = await ScriptedPlatform("bedrock", clock).complete(activity_call())

    assert (result.provider, result.model, result.replayed) == ("bedrock", "bedrock-model", False)


async def test_platform_sends_exactly_four_tries(clock):
    platform = ScriptedPlatform("bedrock", clock, *failures(9))

    with pytest.raises(ModelUnavailable):
        await platform.complete(activity_call())

    assert platform.sent == 4


@pytest.mark.parametrize("error", [ModelRefused("refusal"), ModelTruncated("max_tokens")])
async def test_platform_failed_read_is_raised_after_one_request(clock, error):
    platform = ScriptedPlatform("bedrock", clock, error)

    with pytest.raises(type(error)):
        await platform.complete(activity_call())

    assert platform.sent == 1


async def test_platform_refusals_never_open_the_breaker(clock):
    platform = ScriptedPlatform("bedrock", clock, *[ModelRefused("refusal") for _ in range(6)])

    for _ in range(6):
        with pytest.raises(ModelRefused):
            await platform.complete(activity_call())

    assert platform.breaker.state is BreakerState.CLOSED


@pytest.mark.parametrize("text", ["not json", '{"judgment": "maybe", "quote": "x"}', '{"disposition": "close"}'])
async def test_platform_answer_that_does_not_fit_is_invalid_output(clock, text):
    platform = ScriptedPlatform("bedrock", clock, text)

    with pytest.raises(ModelInvalidOutput):
        await platform.complete(activity_call())


async def test_platform_invalid_output_error_never_quotes_the_answer(clock):
    platform = ScriptedPlatform("bedrock", clock, '{"judgment": "Ilse Marrow", "quote": "x"}')

    with pytest.raises(ModelInvalidOutput) as caught:
        await platform.complete(activity_call())

    assert "Marrow" not in str(caught.value)


async def test_platform_probe_that_is_refused_still_closes_the_breaker(clock):
    platform = ScriptedPlatform("bedrock", clock, *failures(5))
    platform.probes = [ModelRefused("refusal")]
    with pytest.raises(ModelUnavailable):
        await platform.complete(activity_call())

    result = await platform.complete(activity_call())

    assert result.parsed == ACTIVITY


async def test_platform_waits_when_another_caller_opens_the_breaker_during_backoff(clock):
    import asyncio

    platform = ScriptedPlatform("foundry", clock, *failures(1))
    # The first request fails. Other concurrent requests trip the breaker while this call yields.
    for _ in range(4):
        asyncio.get_running_loop().call_soon(platform.breaker.record_failure)

    result = await platform.complete(activity_call())

    assert result.parsed == ACTIVITY


async def test_platform_bounds_repeated_recovery_when_only_the_health_probe_succeeds(clock):
    from tests.unit.adapters.model._platform import GOOD

    platform = ScriptedPlatform("foundry", clock, *failures(20))
    # A failed immediate probe opens the circuit. The next scheduled one succeeds.
    platform.probes = [*failures(1), GOOD] * 4

    with pytest.raises(ModelUnavailable):
        await platform.complete(activity_call())

    assert platform.sent == 16
