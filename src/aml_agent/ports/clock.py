"""Time (docs/contracts.md section 5.5). Retry waits, breaker timers, the poll interval and the deadline use it."""

import datetime as dt
from typing import Protocol


class Clock(Protocol):
    """The only source of time, so tests never wait."""

    def now(self) -> dt.datetime:
        """The current time, with a time zone."""
        ...

    def monotonic(self) -> float:
        """Seconds from an arbitrary start, never going backwards. For durations and timers."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Wait this long."""
        ...
