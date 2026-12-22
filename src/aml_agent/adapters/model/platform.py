"""What both model platforms share: tries, the breaker and checking the answer (docs/contracts.md section 5.1).

A platform's own adapter supplies `send`, one request through its SDK with the SDK's retries off. Everything that must
behave the same on both platforms is here, so the two adapters can't drift apart.
"""

import random as _random
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from aml_agent.contracts import (
    ModelCall,
    ModelError,
    ModelInvalidOutput,
    ModelOutput,
    ModelResult,
    ModelUnavailable,
    Usage,
)
from aml_agent.ports import Clock
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.retry import MODEL_POLICY, BreakerOpen, RequestFailed, call_with_retry

MAX_RECOVERIES = 3
"""How often one call waits out an open breaker and starts its tries again, as in the bank gateway."""


@dataclass(frozen=True)
class PlatformReply:
    """A complete answer from a platform, not yet checked against the output model."""

    text: str
    usage: Usage


class PlatformModelClient(ABC):
    """A `ModelClient` for one platform. `probe_call` is the small call that tells whether the platform is back."""

    def __init__(
        self,
        provider: str,
        model: str,
        *,
        probe_call: ModelCall[Any],
        clock: Clock,
        breaker_failures: int,
        probe_seconds: float,
        random: Callable[[], float] = _random.random,
    ) -> None:
        self.provider = provider
        self.model = model
        self._probe_call = probe_call
        self._clock = clock
        self._random = random
        self.breaker = CircuitBreaker(
            provider, probe=self._probe, clock=clock, failures=breaker_failures, probe_seconds=probe_seconds
        )

    @abstractmethod
    async def send(self, call: ModelCall[Any]) -> PlatformReply:
        """One request. Raises `RequestFailed` on a timeout, dropped connection, 5xx or rate limit, `ModelRefused` when
        the model declines, and `ModelTruncated` when the answer is cut off."""

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        """Answer from this platform alone, waiting while its breaker is open."""
        recoveries = 0
        while True:
            await self.breaker.wait_until_closed()
            try:
                return await self.attempt(call)
            except RequestFailed as failure:
                raise ModelUnavailable(str(failure)) from failure
            except BreakerOpen as opened:
                if opened.__cause__ is None:
                    continue
                recoveries += 1
                if recoveries > MAX_RECOVERIES:
                    await self.breaker.wait_until_closed()
                    raise ModelUnavailable(str(opened.__cause__)) from opened

    async def attempt[OutputT: ModelOutput](
        self, call: ModelCall[OutputT], on_request: Callable[[], None] = lambda: None
    ) -> ModelResult[OutputT]:
        """One round of tries, never waiting for the breaker. `on_request` is called before each request.

        Raises `RequestFailed` when the tries are used and `BreakerOpen` when the platform is down.
        """
        started = self._clock.monotonic()

        async def request() -> tuple[OutputT, Usage]:
            on_request()
            reply = await self.send(call)
            return _checked(reply.text, call.output_model), reply.usage

        answer = await call_with_retry(
            request, policy=MODEL_POLICY, breaker=self.breaker, clock=self._clock, random=self._random
        )
        parsed, usage = answer.value
        return ModelResult[OutputT](
            parsed=parsed,
            provider=self.provider,
            model=self.model,
            usage=usage,
            duration_ms=round((self._clock.monotonic() - started) * 1000),
            tries=answer.tries,
            replayed=False,
        )

    async def _probe(self) -> None:
        try:
            await self.send(self._probe_call)
        except ModelError:
            return  # A refusal or a cut-off answer is still an answer.


def _checked[OutputT: ModelOutput](text: str, output_model: type[OutputT]) -> OutputT:
    """The answer as `output_model`. The error names the fields that are wrong, never what the model wrote."""
    try:
        return output_model.model_validate_json(text)
    except ValidationError as error:
        fields = sorted({str(item["loc"][0]) if item["loc"] else "(the answer)" for item in error.errors()})
        problem = f"{output_model.__name__}: {', '.join(fields)}"
    raise ModelInvalidOutput(problem)
