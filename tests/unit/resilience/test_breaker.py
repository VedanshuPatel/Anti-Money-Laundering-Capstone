"""The circuit breaker (ADR 0003, docs/reliability-slo.md section 4)."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.resilience.breaker import BreakerState, CircuitBreaker
from aml_agent.resilience.retry import RequestFailed


class Probe:
    """Fails the given number of times, then succeeds."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.calls = 0

    async def __call__(self) -> None:
        self.calls += 1
        if self.calls <= self.failures:
            raise RequestFailed("still down")


def _breaker(probe: Probe | None = None, clock: FakeClock | None = None) -> CircuitBreaker:
    return CircuitBreaker("bank", probe=probe or Probe(), clock=clock or FakeClock(), failures=5, probe_seconds=30)


def _fail(breaker: CircuitBreaker, times: int) -> None:
    for _ in range(times):
        breaker.record_failure()


async def test_breaker_four_failures_in_a_row_stays_closed():
    breaker = _breaker()

    _fail(breaker, 4)

    assert breaker.state is BreakerState.CLOSED


async def test_breaker_five_failures_in_a_row_opens():
    breaker = _breaker()

    _fail(breaker, 5)

    assert breaker.state is BreakerState.OPEN
    await breaker.aclose()


async def test_breaker_success_between_failures_resets_the_count():
    breaker = _breaker()
    _fail(breaker, 4)
    breaker.record_success()

    _fail(breaker, 4)

    assert breaker.state is BreakerState.CLOSED


async def test_breaker_late_success_while_open_does_not_close_it():
    breaker = _breaker()
    _fail(breaker, 5)

    breaker.record_success()

    assert breaker.state is BreakerState.OPEN
    await breaker.aclose()


async def test_breaker_open_probes_every_thirty_seconds_until_one_succeeds():
    clock = FakeClock()
    breaker = _breaker(Probe(failures=2), clock)
    _fail(breaker, 5)

    await breaker.wait_until_closed()

    assert clock.sleeps == [30, 30, 30]


async def test_breaker_successful_probe_closes_it():
    breaker = _breaker(Probe())
    _fail(breaker, 5)

    await breaker.wait_until_closed()

    assert breaker.state is BreakerState.CLOSED


async def test_breaker_is_half_open_while_its_probe_is_in_flight():
    seen = []

    async def probe() -> None:
        seen.append(breaker.state)

    breaker = CircuitBreaker("bank", probe=probe, clock=FakeClock(), failures=5, probe_seconds=30)
    _fail(breaker, 5)

    await breaker.wait_until_closed()

    assert seen == [BreakerState.HALF_OPEN]


async def test_breaker_every_waiting_call_continues_after_one_probe():
    probe = Probe()
    breaker = _breaker(probe)
    _fail(breaker, 5)

    await asyncio.gather(*(breaker.wait_until_closed() for _ in range(4)))

    assert probe.calls == 1


async def test_breaker_closed_does_not_wait():
    clock = FakeClock()

    await _breaker(clock=clock).wait_until_closed()

    assert clock.sleeps == []


async def test_breaker_one_waiting_call_cancelled_leaves_the_probe_running():
    breaker = _breaker(Probe(failures=3))
    _fail(breaker, 5)
    waiting = asyncio.create_task(breaker.wait_until_closed())
    await asyncio.sleep(0)
    waiting.cancel()

    await breaker.wait_until_closed()

    assert breaker.state is BreakerState.CLOSED


async def test_breaker_bug_in_the_probe_reaches_the_waiting_call():
    async def probe() -> None:
        raise ZeroDivisionError

    breaker = CircuitBreaker("bank", probe=probe, clock=FakeClock(), failures=5, probe_seconds=30)
    _fail(breaker, 5)

    with pytest.raises(ZeroDivisionError):
        await breaker.wait_until_closed()


async def test_breaker_keeps_probing_after_a_bug_in_the_probe():
    clock, replies = FakeClock(), [ZeroDivisionError(), RequestFailed("still down"), None]

    async def probe() -> None:
        if (reply := replies.pop(0)) is not None:
            raise reply

    breaker = CircuitBreaker("bank", probe=probe, clock=clock, failures=5, probe_seconds=30)
    _fail(breaker, 5)
    with pytest.raises(ZeroDivisionError):
        await breaker.wait_until_closed()
    after_the_bug = breaker.state

    await breaker.wait_until_closed()

    assert (after_the_bug, breaker.state, breaker.status().seconds_open) == (
        BreakerState.OPEN,
        BreakerState.CLOSED,
        90,
    )


async def test_breaker_status_reports_openings_and_time_open():
    breaker = _breaker(Probe(failures=1))
    _fail(breaker, 5)
    await breaker.wait_until_closed()

    status = breaker.status()

    assert (status.times_opened, status.seconds_open) == (1, 60)


async def test_breaker_status_while_open_counts_the_time_so_far():
    clock = FakeClock()
    breaker = _breaker(clock=clock)
    _fail(breaker, 5)
    clock.advance(12)

    status = breaker.status()

    assert status.seconds_open == 12
    await breaker.aclose()


async def test_breaker_check_that_fails_opens_it_at_once():
    breaker = _breaker(Probe(failures=1))

    await breaker.open_if_down()

    assert breaker.state is BreakerState.OPEN
    await breaker.aclose()


async def test_breaker_check_that_is_answered_leaves_it_closed():
    breaker = _breaker(Probe())

    await breaker.open_if_down()

    assert breaker.state is BreakerState.CLOSED


async def test_breaker_check_while_open_sends_no_second_probe():
    probe = Probe()
    breaker = _breaker(probe)
    _fail(breaker, 5)

    await breaker.open_if_down()

    assert probe.calls == 0
    await breaker.aclose()


async def test_breaker_late_failure_does_not_restart_recovery():
    breaker = _breaker()
    _fail(breaker, 5)

    breaker.record_failure()
    await breaker.wait_until_closed()

    assert breaker.status().times_opened == 1


async def test_breaker_ignores_a_failed_probe_after_another_call_opens_it():
    # While the probe is in flight, another request trips the same circuit.
    async def interrupted_probe():
        _fail(breaker, 5)
        raise RequestFailed("probe failed")

    breaker = CircuitBreaker("bank", probe=interrupted_probe, clock=FakeClock(), failures=5, probe_seconds=30)
    try:
        await breaker.open_if_down()

        assert breaker.status().times_opened == 1
    finally:
        await breaker.aclose()
