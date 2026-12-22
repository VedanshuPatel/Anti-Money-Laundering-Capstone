"""Failover between two model platforms (ADR 0002, docs/reliability-slo.md section 5)."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.model.failover import FailoverModelClient
from aml_agent.contracts import ModelRefused, ModelUnavailable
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


async def test_failover_refusal_by_the_primary_is_not_sent_to_the_fallback(client, primary, fallback):
    primary.replies = [ModelRefused("refusal")]

    with pytest.raises(ModelRefused):
        await client.complete(activity_call())

    assert fallback.sent == 0


async def test_failover_outage_of_both_platforms_pauses_the_call_and_never_fails_it(client, primary, fallback):
    primary.replies = failures(5)
    fallback.replies = failures(5)
    with pytest.raises(ModelUnavailable):
        await client.complete(activity_call())

    result = await client.complete(activity_call())

    assert result.tries == 3


async def test_failover_call_that_always_fails_does_not_wait_for_ever(client, primary, fallback):
    primary.replies = failures(500)
    fallback.replies = failures(500)

    for _ in range(3):
        with pytest.raises(ModelUnavailable):
            await client.complete(activity_call())

    assert BreakerState.CLOSED in (primary.breaker.state, fallback.breaker.state)
