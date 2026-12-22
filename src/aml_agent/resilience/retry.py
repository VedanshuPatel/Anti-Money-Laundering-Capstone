"""The only retry layer (docs/reliability-slo.md section 3). The model SDK's and httpx's own retries are off."""

import random as _random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from aml_agent.contracts import AmlAgentError
from aml_agent.ports import Clock
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.failure import BreakerOpen, RequestFailed

__all__ = ["BANK_POLICY", "MODEL_POLICY", "Answer", "BreakerOpen", "RequestFailed", "RetryPolicy", "call_with_retry"]


@dataclass(frozen=True)
class RetryPolicy:
    """How often a call is tried, and the largest wait in seconds before each new try."""

    tries: int
    first_cap: float
    largest_cap: float

    def cap_before_try(self, n: int) -> float:
        """The largest wait before try `n`, counting from 2. It doubles each time up to `largest_cap`."""
        return min(self.first_cap * 2.0 ** (n - 2), self.largest_cap)


BANK_POLICY = RetryPolicy(tries=4, first_cap=0.5, largest_cap=8)
MODEL_POLICY = RetryPolicy(tries=4, first_cap=1, largest_cap=20)


@dataclass(frozen=True)
class Answer[T]:
    value: T
    tries: int


async def call_with_retry[T](
    request: Callable[[], Awaitable[T]],
    *,
    policy: RetryPolicy,
    breaker: CircuitBreaker,
    clock: Clock,
    random: Callable[[], float] = _random.random,
) -> Answer[T]:
    """Send a request until it is answered or its tries are used.

    Raises the last `RequestFailed` when the tries are used: the failure belongs to this call. Raises `BreakerOpen` as
    soon as the breaker is open: the failure is shared, and the caller decides whether to wait or fail over. Any other
    error of ours means that the service answered, so it is raised at once and never retried.
    """
    tries = 0
    while True:
        if not breaker.is_closed:
            raise BreakerOpen(breaker.name)
        tries += 1
        try:
            value = await request()
        except RequestFailed as failure:
            if failure.counts:
                breaker.record_failure()
            if not failure.retry:
                raise
            if not breaker.is_closed:
                raise BreakerOpen(breaker.name) from failure
            if tries == policy.tries:
                raise
            wait = failure.retry_after
            await clock.sleep(random() * policy.cap_before_try(tries + 1) if wait is None else wait)
        except AmlAgentError:
            breaker.record_success()
            raise
        else:
            breaker.record_success()
            return Answer(value, tries)
