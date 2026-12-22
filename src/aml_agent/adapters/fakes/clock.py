"""A clock that moves only when told to, so no test waits."""

import asyncio
import datetime as dt

DEFAULT_START = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


class FakeClock:
    """`sleep` moves time at once by exactly the seconds asked and records them. `advance` moves it without a sleep."""

    def __init__(self, start: dt.datetime = DEFAULT_START) -> None:
        if start.tzinfo is None:
            raise ValueError("the start time needs a time zone")
        self._start = start
        self._elapsed = 0.0
        self.sleeps: list[float] = []

    def now(self) -> dt.datetime:
        return self._start + dt.timedelta(seconds=self._elapsed)

    def monotonic(self) -> float:
        return self._elapsed

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time never goes backwards")
        self._elapsed += seconds

    async def sleep(self, seconds: float) -> None:
        """Moves time, then lets other tasks run once, as a real sleep would."""
        self.advance(seconds)
        self.sleeps.append(seconds)
        await asyncio.sleep(0)
