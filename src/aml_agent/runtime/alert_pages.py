"""`trace.html` and `submissions.html` in the run folder, written with `operations.html` (docs/runbooks.md)."""

import asyncio
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from aml_agent.contracts import TraceEntry
from aml_agent.observability.alert_pages import TraceData, submissions_data, submissions_page, trace_page
from aml_agent.ports import Clock, Journal
from aml_agent.runtime.files import replace_file

_log = logging.getLogger(__name__)


class AlertPages:
    """`trace` gives the entries of one alert. A finished alert's trace is read once, because nothing is added to it."""

    def __init__(
        self,
        folder: Path,
        run_name: str,
        *,
        journal: Journal,
        trace: Callable[[str], Sequence[TraceEntry]],
        clock: Clock,
    ) -> None:
        self.trace_path, self.submissions_path = folder / "trace.html", folder / "submissions.html"
        self._run_name, self._journal, self._trace, self._clock = run_name, journal, trace, clock
        self._data = TraceData()
        self._written: dict[Path, str] = {}
        self._one_at_a_time = asyncio.Lock()

    async def refresh(self) -> None:
        """Write the pages again. They explain the run, so whatever goes wrong is logged and never stops the run."""
        try:
            await self.write()
        except Exception as error:
            # The error's text may hold case data, so only its type is kept.
            _log.warning("the trace and submissions pages could not be written: %s", type(error).__name__)

    async def write(self) -> None:
        """Write each page whose data changed since it was last written."""
        async with self._one_at_a_time:
            state = await self._journal.run_state()
            drafts = await self._journal.posted_drafts()
            wanted = [alert.alert_id for alert in state.alerts if self._data.needs(alert.alert_id)]
            traces = {alert_id: self._trace(alert_id) for alert_id in wanted}
            pages = (
                (self.trace_path, trace_page, self._data.pack(state, traces)),
                (self.submissions_path, submissions_page, submissions_data(drafts, state)),
            )
            for path, page, data in pages:
                if self._written.get(path) != data:
                    replace_file(path, page(data, self._run_name, self._clock.now()))
                    self._written[path] = data
