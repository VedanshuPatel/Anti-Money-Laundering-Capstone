"""The circuit breaker: one per dependency (ADR 0003, docs/reliability-slo.md section 4).

Failed requests in a row open it. While it is open one background task probes the dependency, and the first probe that
is answered closes it. Waiting calls never probe, so however many there are, the dependency sees
one request. A call that has used its tries asks for one probe with `open_if_down`, which tells an outage from a failure
of its own.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from aml_agent.ports import Clock
from aml_agent.resilience.failure import RequestFailed


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True)
class BreakerStatus:
    """What the operations page shows for one breaker."""

    name: str
    state: BreakerState
    opened_at: datetime | None
    """When it last opened. None if it never has."""
    times_opened: int
    seconds_open: float
    """Total time open in this run, including the current opening."""


class CircuitBreaker:
    """Counts one dependency's failed requests and holds calls back while it is down.

    `probe` sends one small request. It returns when the dependency answers and raises `RequestFailed` when it does not.
    """

    def __init__(
        self,
        name: str,
        *,
        probe: Callable[[], Awaitable[object]],
        clock: Clock,
        failures: int,
        probe_seconds: float,
    ) -> None:
        self.name = name
        self._probe = probe
        self._clock = clock
        self._limit = failures
        self._probe_seconds = probe_seconds
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._recovery: asyncio.Task[None] | None = None
        self._opened_at: datetime | None = None
        self._opened_monotonic = 0.0
        self._times_opened = 0
        self._seconds_open = 0.0

    @property
    def state(self) -> BreakerState:
        return self._state

    @property
    def is_closed(self) -> bool:
        """Whether a call may be sent."""
        return self._state is BreakerState.CLOSED

    def record_success(self) -> None:
        """The dependency answered. While the breaker is open only a probe can close it, so this changes nothing."""
        if self.is_closed:
            self._failures = 0

    def record_failure(self) -> None:
        """A request failed. The last one allowed in a row opens the breaker."""
        if not self.is_closed:
            return
        self._failures += 1
        if self._failures >= self._limit:
            self._open()

    async def open_if_down(self) -> None:
        """Probe now, and open if the probe fails.

        One call has fewer tries than the breaker needs failures. With one call in flight an outage would otherwise
        fail that call before anything paused.
        """
        if not self.is_closed:
            return
        try:
            await self._probe()
        except RequestFailed:
            if self.is_closed:
                self._open()

    async def wait_until_closed(self) -> None:
        """Return at once if closed, otherwise when a probe succeeds."""
        while not self.is_closed and self._recovery is not None:
            # Shielded: a cancelled caller must not stop the probe that the others wait for.
            await asyncio.shield(self._recovery)

    def status(self) -> BreakerStatus:
        current = 0.0 if self.is_closed else self._clock.monotonic() - self._opened_monotonic
        return BreakerStatus(self.name, self._state, self._opened_at, self._times_opened, self._seconds_open + current)

    async def aclose(self) -> None:
        """Stop probing. Called once, when the run ends."""
        if self._recovery is not None and not self._recovery.done():
            self._recovery.cancel()
            await asyncio.wait([self._recovery])

    def _open(self) -> None:
        self._state = BreakerState.OPEN
        self._opened_at = self._clock.now()
        self._opened_monotonic = self._clock.monotonic()
        self._times_opened += 1
        self._recovery = asyncio.create_task(self._recover(), name=f"breaker-{self.name}")

    async def _recover(self) -> None:
        """Probe until the dependency answers, then close."""
        while True:
            await self._clock.sleep(self._probe_seconds)
            self._state = BreakerState.HALF_OPEN
            try:
                await self._probe()
            except RequestFailed:
                self._state = BreakerState.OPEN
            except Exception:
                # A bug in the probe reaches the calls that wait now. Probing goes on, so the breaker can still close.
                self._state = BreakerState.OPEN
                self._recovery = asyncio.create_task(self._recover(), name=f"breaker-{self.name}")
                raise
            else:
                break
        self._seconds_open += self._clock.monotonic() - self._opened_monotonic
        self._failures = 0
        self._state = BreakerState.CLOSED
