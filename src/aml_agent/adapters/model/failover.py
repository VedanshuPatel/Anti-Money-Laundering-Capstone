"""Two model platforms behind one `ModelClient` (ADR 0002, docs/reliability-slo.md section 5)."""

import asyncio
from collections.abc import Sequence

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
            await self._wait_until_one_is_closed(self.platforms)
            failure: Exception | None = None
            refusal: ModelRefused | None = None
            were_open: list[PlatformModelClient] = []
            for platform in self.platforms:
                try:
                    result = await platform.attempt(call, count)
                except RequestFailed as error:
                    failure = error
                except BreakerOpen as opened:
                    if isinstance(opened.__cause__, RequestFailed):
                        failure = opened.__cause__
                    were_open.append(platform)
                except ModelRefused as error:
                    refusal = error
                else:
                    elapsed = round((self._clock.monotonic() - started) * 1000)
                    return result.model_copy(update={"tries": sent, "duration_ms": elapsed})
            if refusal is not None:
                raise refusal
            if failure is None:
                continue  # Both breakers opened on other calls before this one sent anything.
            recoveries += 1
            recovered = any(platform.breaker.is_closed for platform in were_open)
            if (not recovered and any(platform.breaker.is_closed for platform in self.platforms)) or (
                recoveries > MAX_RECOVERIES
            ):
                await self._wait_until_one_is_closed(self.platforms)
                raise ModelUnavailable(str(failure)) from failure

    async def _wait_until_one_is_closed(self, platforms: Sequence[PlatformModelClient]) -> None:
        breakers = tuple(platform.breaker for platform in platforms)
        if any(breaker.is_closed for breaker in breakers):
            return
        waits = [asyncio.ensure_future(breaker.wait_until_closed()) for breaker in breakers]
        try:
            done, _ = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            unfinished = [wait for wait in waits if not wait.done()]
            for wait in unfinished:
                wait.cancel()
            if unfinished:
                await asyncio.gather(*unfinished, return_exceptions=True)
        for wait in done:
            wait.result()
