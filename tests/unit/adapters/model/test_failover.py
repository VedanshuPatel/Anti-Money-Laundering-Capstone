"""Failover between two model platforms (ADR 0002, docs/reliability-slo.md section 5)."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.contracts import ModelInvalidOutput, ModelRefused, ModelTruncated, ModelUnavailable
from aml_agent.resilience.breaker import BreakerState
from aml_agent.resilience.retry import RequestFailed
from tests.contract.suites.samples import activity_call
from tests.unit.adapters.model._platform import ScriptedPlatform, failures


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
async def primary(clock):
    platform = ScriptedPlatform("bedrock", clock)
    yield platform
    await platform.breaker.aclose()


@pytest.fixture
async def fallback(clock):
    platform = ScriptedPlatform("foundry", clock)
    yield platform
    await platform.breaker.aclose()


@pytest.fixture
def client(primary, fallback, clock):
    return FailoverModelClient(primary, fallback, clock=clock)


def _open(platform: ScriptedPlatform) -> None:
    for _ in range(5):
        platform.breaker.record_failure()


async def test_failover_healthy_primary_answers(client, fallback):
    result = await client.complete(activity_call())

    assert (result.provider, fallback.sent) == ("bedrock", 0)


async def test_failover_after_four_failed_tries_the_same_call_goes_to_the_fallback(client, primary):
    primary.replies = failures(4)

    result = await client.complete(activity_call())

    assert (primary.sent, result.provider) == (4, "foundry")


async def test_failover_counts_the_tries_on_both_platforms(client, primary, fallback):
    primary.replies = failures(4)
    fallback.replies = failures(1)

    result = await client.complete(activity_call())

    assert result.tries == 6


async def test_failover_duration_covers_both_platforms(client, primary, clock):
    primary.replies = failures(4)

    result = await client.complete(activity_call())

    assert result.duration_ms == round(clock.monotonic() * 1000)


async def test_failover_the_next_call_starts_at_the_primary(client, primary):
    primary.replies = failures(4)
    await client.complete(activity_call())

    result = await client.complete(activity_call())

    assert result.provider == "bedrock"


async def test_failover_with_the_primary_breaker_open_goes_straight_to_the_fallback(client, primary):
    _open(primary)

    result = await client.complete(activity_call())

    assert (primary.sent, result.provider) == (0, "foundry")


async def test_failover_primary_breaker_opening_during_a_call_moves_it_to_the_fallback(client, primary):
    for _ in range(3):
        primary.breaker.record_failure()
    primary.replies = failures(4)

    result = await client.complete(activity_call())

    assert (primary.sent, result.provider) == (2, "foundry")


async def test_failover_after_a_good_probe_calls_return_to_the_primary(client, primary):
    _open(primary)
    await primary.breaker.wait_until_closed()

    result = await client.complete(activity_call())

    assert result.provider == "bedrock"


async def test_failover_with_both_breakers_open_waits_and_then_completes(client, primary, fallback, clock):
    primary.probes = [RequestFailed("down")] * 50
    fallback.probes = [RequestFailed("down")]
    _open(primary)
    _open(fallback)

    result = await client.complete(activity_call())

    assert result.provider == "foundry"


async def test_failover_call_that_fails_on_both_platforms_is_unavailable(client, primary, fallback):
    primary.replies = failures(4)
    fallback.replies = failures(4)

    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    assert (primary.sent, fallback.sent) == (4, 4)


async def test_failover_refusal_by_primary_uses_the_fallback(client, primary, fallback):
    primary.replies = [ModelRefused("refusal")]

    result = await client.complete(activity_call())

    assert (result.provider, primary.sent, fallback.sent) == ("foundry", 1, 1)


async def test_failover_refusal_by_primary_leaves_primary_breaker_closed(client, primary):
    primary.replies = [ModelRefused("refusal")]

    await client.complete(activity_call())

    assert primary.breaker.state is BreakerState.CLOSED


async def test_failover_refusal_by_primary_counts_tries_across_both_platforms(client, primary):
    primary.replies = [ModelRefused("refusal")]

    result = await client.complete(activity_call())

    assert result.tries == 2


async def test_failover_refusal_by_both_platforms_raises_refusal(client, primary, fallback):
    primary.replies = [ModelRefused("primary refused")]
    fallback.replies = [ModelRefused("fallback refused")]

    with pytest.raises(ModelRefused, match="fallback refused"):
        await client.complete(activity_call())


async def test_failover_primary_open_and_fallback_refuses_raises_refusal(client, primary, fallback):
    _open(primary)
    fallback.replies = [ModelRefused("fallback refused")]

    with pytest.raises(ModelRefused, match="fallback refused"):
        await client.complete(activity_call())


async def test_failover_refusal_by_primary_with_open_fallback_breaker_raises_refusal_without_waiting(
    client, primary, fallback, clock
):
    primary.replies = [ModelRefused("primary refused")]
    # Simulate an unrecoverable fallback outage (e.g. expired key) so waiting would hang.
    fallback.probes = failures(50)
    _open(fallback)

    with pytest.raises(ModelRefused, match="primary refused"):
        await client.complete(activity_call())

    assert (fallback.sent, clock.sleeps) == (0, [])


async def test_failover_refusal_by_primary_with_fallback_unavailable_raises_refusal(client, primary, fallback):
    primary.replies = [ModelRefused("primary refused")]
    fallback.replies = failures(4)

    with pytest.raises(ModelRefused, match="primary refused"):
        await client.complete(activity_call())

    assert (primary.sent, fallback.sent) == (1, 4)


async def test_failover_does_not_tight_loop_primary_when_fallback_breaker_is_open(client, primary, fallback):
    fallback.probes = failures(50)
    _open(fallback)
    primary.replies = [RequestFailed("HTTP 400", retry=False, counts=False)] * 5

    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    assert (primary.sent, fallback.sent) == (1, 0)


async def test_failover_retries_primary_when_primary_recovers_while_fallback_fails(client, primary, fallback):
    _open(primary)
    # Fallback sleeps between retries, letting primary's recovery probe close its breaker before the round ends.
    fallback.replies = failures(4)

    result = await client.complete(activity_call())

    assert (result.provider, primary.sent, fallback.sent) == ("bedrock", 1, 4)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ModelTruncated("cut off"), id="truncated"),
        pytest.param(ModelInvalidOutput("bad json"), id="invalid-output"),
    ],
)
async def test_failover_non_refusal_model_error_stays_on_primary(client, primary, fallback, error):
    primary.replies = [error]

    with pytest.raises(type(error)):
        await client.complete(activity_call())

    assert fallback.sent == 0


class _OutagePlatform(ScriptedPlatform):
    """Down, probes included, for the first minute."""

    async def send(self, call):
        if self._clock.monotonic() < 60:
            raise RequestFailed("down")
        return await super().send(call)


@pytest.mark.parametrize("in_flight", [1, 2, 4])
async def test_failover_outage_of_both_platforms_pauses_every_call_and_fails_none(clock, in_flight):
    client = FailoverModelClient(_OutagePlatform("bedrock", clock), _OutagePlatform("foundry", clock), clock=clock)

    results = await asyncio.gather(*(client.complete(activity_call()) for _ in range(in_flight)))

    assert len(results) == in_flight


async def test_failover_primary_asking_for_a_long_wait_goes_straight_to_the_fallback(client, primary, clock):
    primary.replies = [RequestFailed("HTTP 429", retry_after=3600)]

    result = await client.complete(activity_call())

    assert (result.provider, clock.sleeps) == ("foundry", [])


async def test_failover_call_that_always_fails_does_not_wait_for_ever(client, primary, fallback):
    primary.replies = failures(500)
    fallback.replies = failures(500)

    for _ in range(3):
        with pytest.raises(ModelUnavailable):
            await client.complete(activity_call())

    assert BreakerState.CLOSED in (primary.breaker.state, fallback.breaker.state)
