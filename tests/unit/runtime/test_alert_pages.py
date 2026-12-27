"""`trace.html` and `submissions.html` follow the journal and the traces, and never stop a run."""

import asyncio

import pytest

from aml_agent.adapters.fakes import FakeClock, MemoryJournal, MemoryTraceSink
from aml_agent.runtime.alert_pages import AlertPages
from aml_agent.runtime.operations import OperationsPage
from tests.contract.suites.samples import alert_row, draft
from tests.unit.observability._runs import alert_id, model_call


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def journal(clock):
    return MemoryJournal(clock)


@pytest.fixture
def asked():
    return []


@pytest.fixture
def pages(tmp_path, journal, clock, asked):
    sink = MemoryTraceSink()
    sink.write(model_call())

    def trace(wanted):
        asked.append(wanted)
        return sink.entries(wanted)

    return AlertPages(tmp_path / "run", "dev-1", journal=journal, trace=trace, clock=clock)


async def _finish(journal, wanted):
    await journal.record_seen(alert_row(wanted))
    await journal.mark_started(wanted)
    await journal.mark_post_started(wanted, draft(wanted), "hash")
    await journal.mark_receipt_confirmed(wanted)


async def test_both_pages_show_a_finished_alert(pages, journal):
    await _finish(journal, alert_id(1))

    await pages.refresh()

    texts = [path.read_text(encoding="utf-8") for path in (pages.trace_path, pages.submissions_path)]
    assert [alert_id(1) in text for text in texts] == [True, True]


async def test_trace_of_a_finished_alert_is_read_once(pages, journal, asked):
    await _finish(journal, alert_id(1))
    await pages.refresh()

    await pages.refresh()

    assert asked == [alert_id(1)]


async def test_page_with_nothing_new_is_not_written_again(pages, journal):
    await _finish(journal, alert_id(1))
    await pages.refresh()
    pages.trace_path.unlink()

    await pages.refresh()

    assert not pages.trace_path.exists()


async def test_pages_stay_fresh_while_no_alert_ends(pages, tmp_path, journal, clock):
    operations = OperationsPage(
        tmp_path / "operations.html", "dev-1", journal=journal, trace=lambda _: (), breakers=(), clock=clock
    )
    refreshing = asyncio.create_task(operations.keep_fresh(pages.refresh))
    await asyncio.sleep(0.05)

    refreshing.cancel()
    await asyncio.gather(refreshing, return_exceptions=True)

    assert pages.trace_path.exists()


async def test_pages_that_can_not_be_written_log_only_the_type_of_the_error(pages, caplog):
    pages.trace_path.parent.write_text("a file where the folder should be", encoding="utf-8")

    await pages.refresh()

    assert [record.getMessage() for record in caplog.records] == [
        "the trace and submissions pages could not be written: FileExistsError"
    ]
