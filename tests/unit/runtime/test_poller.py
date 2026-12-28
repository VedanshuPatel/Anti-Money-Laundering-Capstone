"""The queue: what starts, in which order, how many at once, and when a run ends."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeClock, MemoryJournal
from aml_agent.contracts import AlertQueue, InvalidRecord, JournalCorrupt, RecordingMissing, ServiceUnavailable
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.failure import RequestFailed
from aml_agent.runtime.config import QueueSettings
from aml_agent.runtime.poller import Poller, until_healthy
from tests.contract.suites.samples import alert_row

A, B, C = "ALR-W001", "ALR-W002", "ALR-W003"


def _queue(*alert_ids, **changes):
    return AlertQueue(alerts=tuple(alert_row(alert_id, **changes) for alert_id in alert_ids))


NO_ANSWER = object()
"""The bank holds the request open."""


class Queue:
    """Gives each answer once, then repeats the last. An error is raised instead of returned."""

    def __init__(self, *answers):
        self._answers = list(answers)
        self.polls = 0

    async def list_alerts(self, ctx):
        self.polls += 1
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(answer, Exception):
            raise answer
        if answer is NO_ANSWER:
            await asyncio.Event().wait()
        return answer


class Work:
    """Finishes each alert, as the pipeline would, and records the most that ran at once."""

    def __init__(self, journal, *, fails=(), fails_once=(), error=None, turns=1):
        self._journal, self._fails, self._turns = journal, fails, turns
        self._fails_once, self._error = list(fails_once), error or ServiceUnavailable("secret text")
        self.started, self.running, self.most = [], 0, 0

    async def __call__(self, alert_id):
        self.started.append(alert_id)
        self.running += 1
        self.most = max(self.most, self.running)
        for _ in range(self._turns):
            await asyncio.sleep(0)
        self.running -= 1
        if alert_id in self._fails:
            raise self._error
        if alert_id in self._fails_once:
            self._fails_once.remove(alert_id)
            raise self._error
        await self._journal.mark_receipt_confirmed(alert_id)


async def _nothing():
    return None


class GivenUp:
    """Ends an alert as the pipeline would, and records the row and why. It fails for the alerts named."""

    def __init__(self, journal, fails=()):
        self._journal, self._fails = journal, fails
        self.calls = []

    async def __call__(self, row, why):
        self.calls.append((row, why))
        if row.alert_id in self._fails:
            raise ServiceUnavailable("secret text")
        await self._journal.mark_receipt_confirmed(row.alert_id)


class Run:
    def __init__(
        self,
        *answers,
        journal=None,
        workers=1,
        only=None,
        stop=True,
        after=_nothing,
        ready=_nothing,
        deadline=None,
        never_drafted=(),
        **work,
    ):
        self.queue = Queue(*answers)
        self.journal = journal or MemoryJournal()
        self.work = Work(self.journal, **work)
        self.clock = FakeClock()
        self.given_up = GivenUp(self.journal, never_drafted)
        self.poller = Poller(
            bank=self.queue,
            journal=self.journal,
            clock=self.clock,
            queue=QueueSettings(stop_when_empty=stop, only=only),
            workers=workers,
            work=self.work,
            after_alert=after,
            ready=ready,
            give_up=self.given_up,
            deadline_seconds=deadline,
        )

    @property
    def reasons(self):
        return [(row.alert_id, why) for row, why in self.given_up.calls]

    async def to_the_end(self):
        await asyncio.wait_for(self.poller.run(), 5)
        return self


# ---------- what starts ----------
async def test_poller_starts_alerts_in_the_order_they_arrive():
    run = await Run(_queue(B, A)).to_the_end()

    assert run.work.started == [B, A]


async def test_poller_starts_an_alert_that_arrives_later():
    run = await Run(_queue(A), _queue(A), _queue(A, B)).to_the_end()

    assert run.work.started == [A, B]


async def test_poller_starts_an_alert_seen_again_once_only():
    run = await Run(_queue(A)).to_the_end()

    assert run.work.started == [A]


async def test_poller_with_only_set_starts_that_alert_and_no_other():
    run = await Run(_queue(A, B, C), only=(B,)).to_the_end()

    assert run.work.started == [B]


async def test_poller_with_an_only_alert_that_never_comes_still_expects_its_entry():
    run = await Run(_queue(A), only=(C,)).to_the_end()

    assert run.poller.seen == {C}


# ---------- a restart ----------
async def test_poller_after_a_restart_starts_only_what_is_unfinished():
    journal = MemoryJournal()
    await Run(_queue(A), journal=journal).to_the_end()

    second = await Run(_queue(A, B), journal=journal).to_the_end()

    assert second.work.started == [B]


async def test_poller_after_a_restart_resumes_an_alert_that_was_not_finished():
    journal = MemoryJournal()
    await journal.record_seen(alert_row(A))

    run = await Run(_queue(A), journal=journal).to_the_end()

    assert run.work.started == [A]


async def test_poller_after_a_restart_still_expects_an_alert_that_left_the_queue():
    journal = MemoryJournal()
    await Run(_queue(A, B), journal=journal).to_the_end()

    second = await Run(_queue(B), journal=journal).to_the_end()

    assert second.poller.seen == {A, B}


# ---------- a changed or unreadable row (G-05) ----------
async def test_poller_does_not_start_a_finished_alert_again_when_its_row_changes():
    run = await Run(_queue(A), _queue(A), _queue(A, review_date="2026-06-11")).to_the_end()

    assert run.work.started == [A]


async def test_poller_reports_a_changed_row_once():
    run = await Run(_queue(A), _queue(A, review_date="2026-06-11")).to_the_end()

    assert [(alert_id, kind) for alert_id, kind, _ in run.journal.exceptions] == [(A, "queue_row_changed")]


async def test_poller_reports_a_row_it_can_not_read():
    row = InvalidRecord(record_type="AlertSummary", record_id=B, fields=("review_date",))
    run = await Run(AlertQueue(alerts=(alert_row(A),), invalid=(row,))).to_the_end()

    assert run.journal.exceptions == [(B, "queue_row_unreadable", "review_date")]


async def test_poller_expects_an_entry_for_a_row_it_can_not_read():
    row = InvalidRecord(record_type="AlertSummary", record_id=B, fields=("review_date",))
    run = await Run(AlertQueue(alerts=(alert_row(A),), invalid=(row,))).to_the_end()

    assert run.poller.seen == {A, B}


async def test_poller_with_only_set_works_an_alert_whose_row_it_can_not_read():
    row = InvalidRecord(record_type="AlertSummary", record_id=B, fields=("review_date",))
    run = await Run(AlertQueue(alerts=(), invalid=(row,)), only=(B,)).to_the_end()

    assert run.work.started == [B]


async def test_poller_after_a_restart_does_not_report_an_unreadable_row_as_changed():
    row = InvalidRecord(record_type="AlertSummary", record_id=A, fields=("review_date",))
    first = await Run(_queue(A)).to_the_end()
    run = await Run(AlertQueue(alerts=(), invalid=(row,)), journal=first.journal).to_the_end()

    assert [kind for _, kind, _ in run.journal.exceptions] == ["queue_row_unreadable"]


async def test_poller_works_an_alert_whose_row_it_can_not_read():
    row = InvalidRecord(record_type="AlertSummary", record_id=B, fields=("review_date",))
    run = await Run(AlertQueue(alerts=(), invalid=(row,))).to_the_end()

    assert run.work.started == [B]


# ---------- when a run ends (G-01) ----------
async def test_poller_with_nothing_left_ends_after_three_polls():
    journal = MemoryJournal()
    await Run(_queue(A), journal=journal).to_the_end()

    again = await Run(_queue(A), journal=journal).to_the_end()

    assert again.queue.polls == 3


@pytest.mark.parametrize(
    "first",
    [
        pytest.param([_queue()] * 6, id="empty"),
        pytest.param([ServiceUnavailable("down")] * 6, id="service-down"),
    ],
)
async def test_poller_does_not_end_before_it_has_seen_a_queue(first):
    run = await Run(*first, _queue(A)).to_the_end()

    assert run.work.started == [A]


async def test_poller_does_not_end_while_an_alert_is_in_progress():
    run = await Run(_queue(A), turns=50).to_the_end()

    assert await run.journal.unfinished_alerts() == ()


async def test_poller_does_not_count_a_failed_poll_as_quiet():
    down = ServiceUnavailable("down")

    run = await Run(_queue(A), _queue(A), down, down, down, down, _queue(A, B)).to_the_end()

    assert run.work.started == [A, B]


async def test_poller_without_stop_when_empty_keeps_polling():
    run = Run(_queue(A), stop=False)

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(run.poller.run(), 0.05)

    assert run.queue.polls > 10


# ---------- workers ----------
@pytest.mark.parametrize("workers", [1, 2, 3])
async def test_poller_runs_no_more_alerts_at_once_than_it_has_workers(workers):
    run = await Run(_queue(*(f"ALR-W{n:03}" for n in range(8))), workers=workers, turns=5).to_the_end()

    assert run.work.most == workers


async def test_poller_goes_on_when_one_alert_fails():
    run = await Run(_queue(A, B), fails=(A,)).to_the_end()

    assert B in run.work.started


async def test_poller_records_a_failed_alert_with_no_case_text():
    run = await Run(_queue(A), fails_once=(A,)).to_the_end()

    assert run.journal.exceptions == [(A, "alert_failed", "ServiceUnavailable")]


# ---------- OP-36: an alert that fails ----------
async def test_poller_tries_a_failed_alert_once_more():
    run = await Run(_queue(A), fails=(A,)).to_the_end()

    assert run.work.started == [A, A]


async def test_poller_does_not_give_up_an_alert_that_failed_once():
    run = await Run(_queue(A), fails_once=(A,)).to_the_end()

    assert run.reasons == []


async def test_poller_gives_up_an_alert_that_failed_twice():
    run = await Run(_queue(A, B), fails=(A,)).to_the_end()

    assert run.reasons == [(A, "alert_failed")]


async def test_poller_gives_up_with_the_queue_row():
    run = await Run(_queue(A), fails=(A,)).to_the_end()

    assert run.given_up.calls[0][0] == alert_row(A)


async def test_poller_never_gives_up_an_alert_whose_recording_is_missing():
    run = await Run(_queue(A), fails=(A,), error=RecordingMissing("none")).to_the_end()

    assert (run.work.started, run.reasons) == ([A], [])


async def test_poller_records_an_alert_it_could_not_give_up():
    run = await Run(_queue(A), fails=(A,), never_drafted=(A,)).to_the_end()

    assert run.journal.exceptions[-1] == (A, "draft_failed", "ServiceUnavailable")


# ---------- OP-36: the deadline ----------
async def test_poller_at_the_deadline_gives_up_every_unfinished_alert():
    run = await Run(_queue(A, B), deadline=25, turns=10_000).to_the_end()

    assert run.reasons == [(A, "deadline_reached"), (B, "deadline_reached")]


async def test_poller_at_the_deadline_leaves_a_finished_alert_alone():
    run = await Run(_queue(A), stop=False, deadline=100).to_the_end()

    assert run.reasons == []


async def test_poller_at_the_deadline_ends_a_run_that_waits_for_a_breaker():
    async def never():
        await asyncio.Event().wait()

    run = await Run(_queue(A), ready=never, deadline=25).to_the_end()

    assert run.reasons == [(A, "deadline_reached")]


async def test_poller_at_the_deadline_ends_a_poll_that_gets_no_answer():
    run = await Run(_queue(A), NO_ANSWER, deadline=25, turns=10_000).to_the_end()

    assert run.reasons == [(A, "deadline_reached")]


async def test_poller_at_the_deadline_ends_a_first_poll_that_gets_no_answer():
    run = await Run(NO_ANSWER, deadline=25).to_the_end()

    assert run.clock.monotonic() == 25


async def test_poller_at_the_deadline_updates_the_output():
    updates = []

    async def after():
        updates.append(1)

    await Run(_queue(A), after=after, deadline=25, turns=10_000).to_the_end()

    assert updates == [1]


async def test_poller_with_a_deadline_never_sleeps_past_it():
    run = await Run(_queue(A), stop=False, deadline=25).to_the_end()

    assert run.clock.monotonic() == 25


async def test_poller_updates_the_output_after_every_alert():
    updates = []

    async def after():
        updates.append(1)

    await Run(_queue(A, B), after=after).to_the_end()

    assert len(updates) == 2


async def test_poller_stops_when_the_output_can_not_be_saved():
    async def after():
        raise JournalCorrupt("disk")

    with pytest.raises(JournalCorrupt):
        await Run(_queue(A), after=after).to_the_end()


async def test_poller_that_never_ends_by_itself_still_stops_when_the_output_can_not_be_saved():
    async def after():
        raise JournalCorrupt("disk")

    with pytest.raises(JournalCorrupt):
        await Run(_queue(A), after=after, stop=False).to_the_end()


# ---------- an open breaker ----------
def _breaker(probe=_nothing):
    return CircuitBreaker("bank", probe=probe, clock=FakeClock(), failures=1, probe_seconds=30)


async def _down():
    raise RequestFailed("down")


async def test_poller_starts_no_alert_until_it_may():
    allowed = asyncio.Event()
    run = Run(_queue(A), ready=allowed.wait)
    task = asyncio.create_task(run.to_the_end())
    await asyncio.sleep(0.01)
    started_before = list(run.work.started)

    allowed.set()
    await task

    assert (started_before, run.work.started) == ([], [A])


@pytest.mark.parametrize(
    ("needed_open", "models_open", "waits"),
    [
        pytest.param(False, [False, False], False, id="all-closed"),
        pytest.param(True, [False, False], True, id="bank-open"),
        pytest.param(False, [True, False], False, id="one-model-open"),
        pytest.param(False, [True, True], True, id="both-models-open"),
    ],
)
async def test_until_healthy_waits_only_while_an_alert_could_not_be_worked(needed_open, models_open, waits):
    bank, *models = breakers = [_breaker(_down) for _ in range(3)]
    [
        breaker.record_failure()
        for breaker, is_open in zip(breakers, [needed_open, *models_open], strict=True)
        if is_open
    ]

    task = asyncio.create_task(until_healthy([bank], models))
    await asyncio.sleep(0.01)
    waiting = not task.done()

    task.cancel()
    await asyncio.gather(*(breaker.aclose() for breaker in breakers))
    assert waiting is waits


async def test_until_healthy_returns_when_one_model_platform_is_back():
    models = [_breaker(), _breaker(_down)]
    [breaker.record_failure() for breaker in models]

    await asyncio.wait_for(until_healthy([], models), 5)

    await models[1].aclose()
    assert models[0].is_closed


async def test_poller_ignores_an_invalid_row_excluded_by_the_filter():
    row = InvalidRecord(record_type="AlertSummary", record_id=B, fields=("review_date",))
    found = AlertQueue(alerts=(alert_row(A),), invalid=(row,))

    run = await Run(found, only=(A,)).to_the_end()

    assert run.journal.exceptions == []


async def test_until_healthy_rechecks_a_dependency_that_fails_while_another_recovers():
    # The second dependency recovers just as the bank stops answering.
    recovery = asyncio.Event()
    bank = _breaker(recovery.wait)

    async def restore_second():
        bank.record_failure()

    second = _breaker(restore_second)
    second.record_failure()

    ready = asyncio.create_task(until_healthy([bank, second], []))
    await second.wait_until_closed()
    await asyncio.sleep(0)
    returned_early = ready.done()
    recovery.set()
    await ready

    assert not returned_early


async def test_poller_continues_when_bank_probe_raises_unexpected_error_while_alerts_wait():
    first_probe = asyncio.Event()
    attempts = 0

    async def flaky_probe():
        # Hold the first probe until alert A is waiting in ready(), then raise an unexpected bug; second probe succeeds.
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            await first_probe.wait()
            raise RuntimeError("probe bug")

    bank = _breaker(flaky_probe)
    bank.record_failure()
    run = Run(_queue(A), ready=lambda: until_healthy([bank], []))
    task = asyncio.create_task(run.to_the_end())
    await asyncio.sleep(0.01)
    first_probe.set()
    await task
    await bank.aclose()

    assert (run.work.started, run.journal.exceptions) == ([A], [(A, "alert_failed", "RuntimeError")])


async def test_poller_gives_up_alert_instead_of_stopping_run_when_ready_keeps_raising():
    async def broken_ready():
        raise RuntimeError("probe bug")

    run = await Run(_queue(A), ready=broken_ready).to_the_end()

    assert run.reasons == [(A, "alert_failed")]


async def test_poller_keeps_polling_when_queue_read_raises_unexpected_error():
    run = await Run(RuntimeError("unexpected probe bug"), _queue(A)).to_the_end()

    assert run.work.started == [A]
