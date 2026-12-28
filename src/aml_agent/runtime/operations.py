"""`operations.html` in the run folder: written again after every alert, and between alerts (plan §9.3)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from aml_agent.contracts import NO_ALERT, AlertState, RunState, TraceEntry
from aml_agent.observability.page import render
from aml_agent.observability.signals import measure
from aml_agent.observability.summary import TraceSummary, summarize
from aml_agent.ports import Clock, Journal
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.runtime.files import replace_file

REFRESH_SECONDS = 30
"""How often the page is written while no alert ends [Assumed]. In an outage none does, and that is when it is read."""

_log = logging.getLogger(__name__)


class OperationsPage:
    """`trace` gives the entries of one alert. A finished alert's trace is read once, because nothing is added to it."""

    def __init__(
        self,
        path: Path,
        run_name: str,
        *,
        journal: Journal,
        trace: Callable[[str], Sequence[TraceEntry]],
        breakers: Sequence[CircuitBreaker],
        clock: Clock,
    ) -> None:
        self.path = path
        self._run_name, self._journal, self._trace = run_name, journal, trace
        self._breakers, self._clock = breakers, clock
        self._finished: dict[str, TraceSummary] = {}
        self._one_at_a_time = asyncio.Lock()

    async def refresh(self) -> None:
        """Write the page again. It explains the run, so whatever goes wrong here is logged and never stops the run."""
        async with self._one_at_a_time:
            try:
                state = await self._journal.run_state()
                breakers = [breaker.status() for breaker in self._breakers]
                report = measure(state, self._summaries(state), breakers=breakers, now=self._clock.now())
                replace_file(self.path, render(report, self._run_name))
            except Exception as error:
                # The error's text may hold case data, so only its type is kept.
                _log.warning("the operations page could not be written: %s", type(error).__name__)

    async def keep_fresh(self, *others: Callable[[], Awaitable[None]]) -> None:
        """Refresh until cancelled, and the run's other pages with it."""
        while True:
            await self._clock.sleep(REFRESH_SECONDS)
            await self.refresh()
            for refresh in others:
                await refresh()

    def _summaries(self, state: RunState) -> dict[str, TraceSummary]:
        found = {alert.alert_id: self._summary(alert) for alert in state.alerts}
        return found | {NO_ALERT: summarize(self._trace(NO_ALERT))}

    def _summary(self, alert: AlertState) -> TraceSummary:
        if alert.alert_id in self._finished:
            return self._finished[alert.alert_id]
        summary = summarize(self._trace(alert.alert_id))
        if alert.receipt_confirmed is not None:
            self._finished[alert.alert_id] = summary
        return summary
