"""The one retry layer (docs/reliability-slo.md section 3)."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.contracts import NotFound
from aml_agent.resilience.breaker import BreakerState, CircuitBreaker
from aml_agent.resilience.retry import BANK_POLICY, MODEL_POLICY, BreakerOpen, RequestFailed, call_with_retry


class Request:
    """Raises each given error in turn, then answers "ok"."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.sent = 0

    async def __call__(self) -> str:
        self.sent += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


async def _probe() -> None:
    return None


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
async def breaker(clock):
    breaker = CircuitBreaker("bank", probe=_probe, clock=clock, failures=5, probe_seconds=30)
    yield breaker
    await breaker.aclose()


def _failures(count: int) -> list[RequestFailed]:
    return [RequestFailed("HTTP 500") for _ in range(count)]


async def test_retry_first_answer_is_returned_with_one_try(clock, breaker):
    answer = await call_with_retry(Request(), policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert (answer.value, answer.tries) == ("ok", 1)


async def test_retry_answer_after_three_failures_took_four_tries(clock, breaker):
    answer = await call_with_retry(Request(*_failures(3)), policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert (answer.value, answer.tries) == ("ok", 4)


async def test_retry_fourth_failure_is_raised_and_not_tried_again(clock, breaker):
    request = Request(*_failures(4))

    with pytest.raises(RequestFailed):
        await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert request.sent == 4


async def test_retry_other_error_is_raised_at_once(clock, breaker):
    request = Request(NotFound("TX-1"))

    with pytest.raises(NotFound):
        await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert request.sent == 1


@pytest.mark.parametrize(
    ("policy", "caps"),
    [
        pytest.param(BANK_POLICY, [0.5, 1, 2], id="bank"),
        pytest.param(MODEL_POLICY, [1, 2, 4], id="model"),
    ],
)
async def test_retry_waits_grow_up_to_a_cap_that_doubles(clock, breaker, policy, caps):
    request = Request(*_failures(3))

    await call_with_retry(request, policy=policy, breaker=breaker, clock=clock, random=lambda: 1.0)

    assert clock.sleeps == caps


async def test_retry_wait_is_a_random_share_of_the_cap(clock, breaker):
    request = Request(*_failures(1))

    await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock, random=lambda: 0.5)

    assert clock.sleeps == [0.25]


def test_retry_cap_never_passes_the_largest():
    assert BANK_POLICY.cap_before_try(20) == 8


async def test_retry_waits_as_long_as_the_service_states(clock, breaker):
    request = Request(RequestFailed("HTTP 429", retry_after=7))

    await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert clock.sleeps == [7]


async def test_retry_five_failed_requests_across_calls_open_the_breaker(clock, breaker):
    with pytest.raises(RequestFailed):
        await call_with_retry(Request(*_failures(4)), policy=BANK_POLICY, breaker=breaker, clock=clock)

    with pytest.raises(BreakerOpen):
        await call_with_retry(Request(*_failures(1)), policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert breaker.state is BreakerState.OPEN


async def test_retry_with_the_breaker_open_sends_nothing(clock, breaker):
    for _ in range(5):
        breaker.record_failure()
    request = Request()

    with pytest.raises(BreakerOpen):
        await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert request.sent == 0


async def test_retry_failure_that_does_not_count_leaves_the_breaker_closed(clock, breaker):
    for _ in range(4):
        breaker.record_failure()
    request = Request(RequestFailed("HTTP 429", counts=False))

    await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert breaker.state is BreakerState.CLOSED


async def test_retry_failure_that_may_not_be_resent_is_raised_even_as_the_breaker_opens(clock, breaker):
    for _ in range(4):
        breaker.record_failure()
    request = Request(RequestFailed("no answer", retry=False))

    with pytest.raises(RequestFailed):
        await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert (request.sent, breaker.state) == (1, BreakerState.OPEN)


async def test_retry_an_error_the_service_answered_with_resets_the_count(clock, breaker):
    for _ in range(4):
        breaker.record_failure()
    with pytest.raises(NotFound):
        await call_with_retry(Request(NotFound("TX-1")), policy=BANK_POLICY, breaker=breaker, clock=clock)

    breaker.record_failure()

    assert breaker.state is BreakerState.CLOSED


async def test_retry_last_failure_with_the_service_down_is_shared_and_not_this_calls(clock):
    async def down() -> None:
        raise RequestFailed("down")

    breaker = CircuitBreaker("bank", probe=down, clock=clock, failures=5, probe_seconds=30)

    with pytest.raises(BreakerOpen):
        await call_with_retry(Request(*_failures(4)), policy=BANK_POLICY, breaker=breaker, clock=clock)

    await breaker.aclose()


async def test_retry_model_wait_longer_than_the_limit_is_not_waited_for(clock, breaker):
    request = Request(RequestFailed("HTTP 429", retry_after=3600))

    with pytest.raises(RequestFailed):
        await call_with_retry(request, policy=MODEL_POLICY, breaker=breaker, clock=clock)

    assert (request.sent, clock.sleeps) == (1, [])


async def test_retry_model_wait_at_the_limit_is_waited_for(clock, breaker):
    request = Request(RequestFailed("HTTP 429", retry_after=20))

    await call_with_retry(request, policy=MODEL_POLICY, breaker=breaker, clock=clock)

    assert clock.sleeps == [20]


async def test_retry_bank_wait_at_the_limit_is_waited_for(clock, breaker):
    request = Request(RequestFailed("HTTP 429", retry_after=120, counts=False))

    await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert clock.sleeps == [120]


@pytest.mark.parametrize(
    "seconds",
    [
        pytest.param(121, id="just-over-limit"),
        pytest.param(86400, id="one-day"),
    ],
)
async def test_retry_bank_wait_longer_than_the_limit_is_not_waited_for(clock, breaker, seconds):
    request = Request(RequestFailed("HTTP 429", retry_after=seconds, counts=False))

    with pytest.raises(RequestFailed):
        await call_with_retry(request, policy=BANK_POLICY, breaker=breaker, clock=clock)

    assert (request.sent, clock.sleeps) == (1, [])
