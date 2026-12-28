"""Two model platforms behind one `ModelClient` (ADR 0002, docs/reliability-slo.md section 5)."""

import asyncio

from aml_agent.adapters.model.platform import MAX_RECOVERIES, PlatformModelClient
from aml_agent.contracts import ModelCall, ModelOutput, ModelRefused, ModelResult, ModelUnavailable
from aml_agent.ports import Clock
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.retry import BreakerOpen, RequestFailed


class FailoverModelClient:
    """Every call starts at the primary and moves to the fallback when the primary fails or is down."""

    def __init__(self, primary: PlatformModelClient, fallback: PlatformModelClient, *, clock: Clock) -> None:
        self.platforms = (primary, fallback)
        self._clock = clock

    @property
    def breakers(self) -> tuple[CircuitBreaker, ...]:
        """Primary, then fallback. The poller starts no alert while both are open."""
        return tuple(platform.breaker for platform in self.platforms)

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        started = self._clock.monotonic()
        sent = 0

        def count() -> None:
            nonlocal sent
            sent += 1

        recoveries = 0
        while True:
            await self._wait_until_one_is_closed()
            failure: Exception | None = None
            refusal: ModelRefused | None = None
            for platform in self.platforms:
                try:
                    result = await platform.attempt(call, count)
                except RequestFailed as error:
                    failure = error
                except BreakerOpen as opened:
                    failure = opened.__cause__ if isinstance(opened.__cause__, RequestFailed) else failure
                except ModelRefused as error:
                    refusal = error
                else:
                    elapsed = round((self._clock.monotonic() - started) * 1000)
                    return result.model_copy(update={"tries": sent, "duration_ms": elapsed})
            if refusal is not None:
                raise refusal
            if failure is None:
                continue  # Both breakers opened on other calls before this one sent anything.
            # With no breaker open the failure belongs to this call. With one open it may be the outage, so try again.
            recoveries += 1
            if all(breaker.is_closed for breaker in self.breakers) or recoveries > MAX_RECOVERIES:
                await self._wait_until_one_is_closed()
                raise ModelUnavailable(str(failure)) from failure

    async def _wait_until_one_is_closed(self) -> None:
        if any(breaker.is_closed for breaker in self.breakers):
            return
        waits = [asyncio.ensure_future(breaker.wait_until_closed()) for breaker in self.breakers]
        try:
            done, _ = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in waits:
                wait.cancel()
        for wait in done:
            wait.result()
