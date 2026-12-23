"""`operations.html` is written again from the journal and the traces, and never stops a run (plan §9.3)."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeClock, MemoryJournal, MemoryTraceSink
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.failure import RequestFailed
from aml_agent.runtime.operations import OperationsPage
from tests.contract.suites.samples import alert_row, draft
from tests.unit.observability._runs import alert_id, model_call


class Reads:
    """The traces, and which were read."""

    def __init__(self, sink):
        self._sink, self.asked = sink, []

    def __call__(self, wanted):
        self.asked.append(wanted)
        return self._sink.entries(wanted)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def journal(clock):
    return MemoryJournal(clock)


@pytest.fixture
def reads():
    sink = MemoryTraceSink()
    sink.write(model_call("0.10"))
    return Reads(sink)


@pytest.fixture
def page(tmp_path, journal, reads, clock):
    return OperationsPage(
        tmp_path / "run" / "operations.html", "dev-1", journal=journal, trace=reads, breakers=(), clock=clock
    )


async def _finish(journal, clock, wanted):
    await journal.record_seen(alert_row(wanted))
    await journal.mark_started(wanted)
    clock.advance(120)
    await journal.mark_post_started(wanted, draft(wanted), "hash")
    await journal.mark_receipt_confirmed(wanted)


async def test_page_after_a_finished_alert_shows_its_time_and_its_cost(page, journal, clock):
    await _finish(journal, clock, alert_id(1))

    await page.refresh()

    text = page.path.read_text(encoding="utf-8")
    assert ("2.0 min" in text, "USD 0.100" in text) == (True, True)


async def test_page_is_written_again_at_the_next_refresh(page, journal, clock):
    await page.refresh()
    await _finish(journal, clock, alert_id(1))

    await page.refresh()

    assert "2.0 min" in page.path.read_text(encoding="utf-8")


async def test_page_reads_the_trace_of_a_finished_alert_once(page, journal, clock, reads):
    await _finish(journal, clock, alert_id(1))
    await page.refresh()

    await page.refresh()

    assert reads.asked.count(alert_id(1)) == 1


async def test_page_reads_the_trace_of_an_unfinished_alert_each_time(page, journal, reads):
    await journal.record_seen(alert_row(alert_id(1)))
    await journal.mark_started(alert_id(1))
    await page.refresh()

    await page.refresh()

    assert reads.asked.count(alert_id(1)) == 2


async def test_page_that_can_not_be_written_never_raises(page, journal):
    page.path.parent.write_text("a file where the folder should be", encoding="utf-8")

    await page.refresh()

    assert not page.path.exists()


async def test_page_that_can_not_be_written_logs_only_the_type_of_the_error(page, caplog):
    page.path.parent.write_text("a file where the folder should be", encoding="utf-8")

    await page.refresh()

    assert [record.getMessage() for record in caplog.records] == [
        "the operations page could not be written: FileExistsError"
    ]


# ---------- while no alert ends ----------
async def test_page_stays_fresh_while_no_alert_ends(page, journal):
    refreshing = asyncio.create_task(page.keep_fresh())
    await asyncio.sleep(0.05)

    refreshing.cancel()
    await asyncio.gather(refreshing, return_exceptions=True)

    assert page.path.exists()


async def test_page_shows_a_breaker_that_is_open_now(tmp_path, journal, reads, clock):
    async def probe():
        raise RequestFailed("down")

    breaker = CircuitBreaker("bank", probe=probe, clock=clock, failures=1, probe_seconds=30)
    page = OperationsPage(tmp_path / "p.html", "dev-1", journal=journal, trace=reads, breakers=[breaker], clock=clock)
    breaker.record_failure()

    await page.refresh()
    await breaker.aclose()

    assert "<td>bank</td><td>open</td>" in page.path.read_text(encoding="utf-8")
