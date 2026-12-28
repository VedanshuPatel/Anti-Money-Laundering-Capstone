"""Watch the queue and work every alert in it (plan §4, docs/architecture.md section 6).

One task polls. Each alert is one task, and no more than `workers` run at once. The journal says what is left to do,
so a new alert and one that an earlier run left unfinished are started the same way, in the order first seen.
An alert that fails is tried once more. One that fails again, or is not finished at the deadline, is given up: it ends
with a draft that says what was not checked (OP-36).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from aml_agent.contracts import (
    AlertQueue,
    AlertSummary,
    CallContext,
    InvalidRecord,
    RecordingMissing,
    SeenStatus,
)
from aml_agent.ports import BankGateway, Clock, Journal
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.runtime.config import QueueSettings

QUIET_POLLS = 3
"""How many polls with nothing new and nothing in progress end a run with `queue.stop_when_empty`."""
TRIES = 2
"""How often an alert is worked in one run, each time from its last saved step (plan §4)."""
UNKNOWN = "unknown"

_log = logging.getLogger(__name__)


async def until_healthy(needed: Sequence[CircuitBreaker], one_of: Sequence[CircuitBreaker]) -> None:
    """Return when every breaker in `needed` and at least one in `one_of` is closed, all at the same moment."""
    while True:
        for breaker in needed:
            await breaker.wait_until_closed()
        if one_of and not any(breaker.is_closed for breaker in one_of):
            waits = [asyncio.ensure_future(breaker.wait_until_closed()) for breaker in one_of]
            try:
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for wait in waits:
                    wait.cancel()
        elif all(breaker.is_closed for breaker in needed):
            return


class Poller:
    """`work` takes one alert to its end. `after_alert` runs each time one ends. `ready` returns when one may start.

    `give_up` ends an alert that could not be finished. It gets the queue row and `alert_failed` or `deadline_reached`.
    """

    def __init__(
        self,
        *,
        bank: BankGateway,
        journal: Journal,
        clock: Clock,
        queue: QueueSettings,
        workers: int,
        work: Callable[[str], Awaitable[object]],
        after_alert: Callable[[], Awaitable[None]],
        ready: Callable[[], Awaitable[None]],
        give_up: Callable[[AlertSummary, str], Awaitable[object]],
        deadline_seconds: float | None = None,
    ) -> None:
        self._bank, self._journal, self._clock, self._queue = bank, journal, clock, queue
        self._work, self._after_alert, self._ready, self._give_up = work, after_alert, ready, give_up
        self._deadline = None if deadline_seconds is None else clock.monotonic() + deadline_seconds
        self._rows: dict[str, AlertSummary] = {}
        self._free = asyncio.Semaphore(workers)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._reported: set[str] = set()
        self._queue_was_filled = False
        self.seen: set[str] = set(queue.only or ())
        """Every alert that must have an entry in `submissions.json`."""

    @property
    def current_queue(self) -> AlertQueue:
        """Queue summaries seen in this run, for B-09 cross-references without extra bank reads."""
        return AlertQueue(alerts=tuple(self._rows.values()), invalid=())

    async def run(self) -> None:
        """Poll until stopped, or with `stop_when_empty` until the queue is done."""
        quiet = 0
        # An alert an earlier run saw may have left the queue. It still needs its entry.
        self.seen.update(await self._journal.seen_alerts())
        try:
            while not self._time_is_up():
                self._raise_if_broken()
                answered = await self._poll()
                started = await self._start_unfinished()
                busy = started or any(not task.done() for task in self._tasks.values())
                quiet = 0 if busy or not self._queue_was_filled else quiet + answered
                if self._queue.stop_when_empty and quiet >= QUIET_POLLS:
                    self._raise_if_broken()
                    return
                await self._clock.sleep(self._until_next_poll())
            await self._end_at_the_deadline()
        finally:
            await self._stop()

    def _time_is_up(self) -> bool:
        return self._deadline is not None and self._clock.monotonic() >= self._deadline

    def _until_next_poll(self) -> float:
        if self._deadline is None:
            return self._queue.poll_seconds
        return max(0.0, min(self._queue.poll_seconds, self._deadline - self._clock.monotonic()))

    async def _end_at_the_deadline(self) -> None:
        """Stop the work and give each unfinished alert its draft. One that waits for the bank holds up no other."""
        await self._stop()
        self._raise_if_broken()
        left = [alert_id for alert_id in await self._journal.unfinished_alerts() if self._chosen(alert_id)]
        _log.warning("the deadline is reached with %d alerts unfinished", len(left))
        await asyncio.gather(*(self._end_unfinished(alert_id, "deadline_reached") for alert_id in left))
        await self._after_alert()

    async def _end_unfinished(self, alert_id: str, why: str) -> None:
        try:
            await self._give_up(self._rows.get(alert_id) or self._unknown_row(alert_id), why)
        except Exception as error:
            _log.error("alert %s has no draft: %s", alert_id, type(error).__name__)
            await self._journal.record_exception(alert_id, "draft_failed", type(error).__name__)

    def _raise_if_broken(self) -> None:
        """An alert that fails is recorded and ends normally. A task that raises means the journal or a file failed."""
        for task in self._tasks.values():
            if task.done() and not task.cancelled() and (error := task.exception()) is not None:
                raise error

    def _chosen(self, alert_id: str) -> bool:
        return self._queue.only is None or alert_id in self._queue.only

    async def _poll(self) -> bool:
        """Read the queue and record each alert. False when it could not be read, which never ends a run."""
        try:
            found = await self._list_until_the_deadline()
        except Exception as error:
            _log.warning("the queue could not be read: %s", type(error).__name__)
            return False
        if found is None:
            return False
        self._queue_was_filled = self._queue_was_filled or bool(found.alerts or found.invalid)
        for record in found.invalid:
            if record.record_id is None or self._chosen(record.record_id):
                await self._record_unreadable(record)
        for row in found.alerts:
            if self._chosen(row.alert_id):
                await self._record(row)
        return True

    async def _list_until_the_deadline(self) -> AlertQueue | None:
        """The queue, or None when the deadline came first. A read can wait for minutes while the bank is down."""
        reading = asyncio.ensure_future(self._bank.list_alerts(CallContext.outside_alert("poller")))
        if self._deadline is None:
            return await reading
        deadline: asyncio.Future[None] | None = None
        try:
            await asyncio.wait([reading], timeout=0)
            if not reading.done():
                left = max(0.0, self._deadline - self._clock.monotonic())
                deadline = asyncio.ensure_future(self._clock.sleep(left))
                await asyncio.wait((reading, deadline), return_when=asyncio.FIRST_COMPLETED)
            return await reading if reading.done() else None
        finally:
            reading.cancel()
            if deadline is not None:
                deadline.cancel()
            await asyncio.gather(reading, return_exceptions=True)

    async def _record_unreadable(self, record: InvalidRecord) -> None:
        """An alert whose row can't be read is worked like any other. If its own record is bad too, it is given up."""
        await self._report(record.record_id or "none", "queue_row_unreadable", ", ".join(record.fields))
        # `seen` also holds the IDs of `queue.only`, which are expected and not yet recorded.
        if record.record_id is not None and record.record_id not in await self._journal.seen_alerts():
            await self._record(self._unknown_row(record.record_id))

    def _unknown_row(self, alert_id: str) -> AlertSummary:
        today = self._clock.now().date()
        return AlertSummary(
            alert_id=alert_id,
            customer_id=UNKNOWN,
            account_id=UNKNOWN,
            rule_id=UNKNOWN,
            alert_date=today,
            review_date=today,
        )

    async def _record(self, row: AlertSummary) -> None:
        self.seen.add(row.alert_id)
        self._rows[row.alert_id] = row
        if await self._journal.record_seen(row) is SeenStatus.CHANGED:
            # A finished alert gets no second draft. An unfinished one goes on.
            await self._report(row.alert_id, "queue_row_changed", "The queue row differs from the one first seen")

    async def _report(self, alert_id: str, kind: str, detail: str) -> None:
        """Record an exception once per run, however many polls show it."""
        if f"{kind} {alert_id}" not in self._reported:
            self._reported.add(f"{kind} {alert_id}")
            await self._journal.record_exception(alert_id, kind, detail)

    async def _start_unfinished(self) -> bool:
        waiting = [
            alert_id
            for alert_id in await self._journal.unfinished_alerts()
            if alert_id not in self._tasks and self._chosen(alert_id)
        ]
        for alert_id in waiting:
            self.seen.add(alert_id)
            self._tasks[alert_id] = asyncio.create_task(self._alert(alert_id), name=f"alert-{alert_id}")
        return bool(waiting)

    async def _alert(self, alert_id: str) -> None:
        async with self._free:
            if not await self._finished(alert_id):
                await self._end_unfinished(alert_id, "alert_failed")
            await self._after_alert()

    async def _finished(self, alert_id: str) -> bool:
        """Work the alert, once more if it fails. A shared outage is not a failure: `ready` waits for its end."""
        for _ in range(TRIES):
            try:
                await self._ready()
            except Exception as error:
                await self._record_failure(alert_id, error)
                continue
            await self._journal.mark_started(alert_id)
            try:
                await self._work(alert_id)
            except Exception as error:
                await self._record_failure(alert_id, error)
                if isinstance(error, RecordingMissing):
                    return True  # Only a replay gets here. A made-up draft would hide the missing recording.
            else:
                return True
        return False

    async def _record_failure(self, alert_id: str, error: Exception) -> None:
        # The others go on. The error's text may hold case data, so only its type is kept.
        _log.error("alert %s failed: %s", alert_id, type(error).__name__)
        await self._journal.record_exception(alert_id, "alert_failed", type(error).__name__)

    async def _stop(self) -> None:
        """Cancel what is still running. A restart resumes it from its last saved step."""
        for task in self._tasks.values():
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
