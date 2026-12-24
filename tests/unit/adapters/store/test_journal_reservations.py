"""A restart must respect both the saved dataset and the screening attempt budget."""

import pytest

from aml_agent.adapters.fakes import FakeClock, MemoryJournal
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import JournalCorrupt, RunMismatch
from tests.contract.suites.samples import RUN, answer, attempt

ALERT = "ALR-W001"
NAME = "corran mills"


@pytest.fixture(params=["memory", "sqlite"])
async def journal(request, tmp_path):
    if request.param == "memory":
        yield MemoryJournal()
    else:
        async with open_journal(tmp_path / "journal.sqlite", clock=FakeClock()) as opened:
            yield opened


async def test_reopening_the_same_run_keeps_the_previous_reservation(journal):
    await journal.open_run(RUN)
    await journal.record_screening_attempt(ALERT, NAME, 1)

    await journal.open_run(RUN)

    assert await journal.screening_attempts(ALERT, NAME) == 1


async def test_journal_rejects_reusing_the_run_for_a_different_dataset(journal):
    await journal.open_run(RUN)
    other = RUN.model_copy(update={"dataset": "different"})

    with pytest.raises(RunMismatch, match="dataset"):
        await journal.open_run(other)


async def test_releasing_an_unsent_search_restores_one_attempt(journal):
    await journal.record_screening_attempt(ALERT, NAME, 1)
    await journal.save_screening_result(ALERT, attempt(1), None)
    await journal.record_screening_attempt(ALERT, NAME, 2)

    await journal.release_screening_attempt(ALERT, NAME, 2)

    assert await journal.screening_attempts(ALERT, NAME) == 1


async def test_completed_search_cannot_be_released(journal):
    await journal.record_screening_attempt(ALERT, NAME, 1)
    await journal.save_screening_result(ALERT, attempt(1), answer())

    with pytest.raises(JournalCorrupt, match="pending"):
        await journal.release_screening_attempt(ALERT, NAME, 1)


async def test_completed_search_cannot_be_replaced_by_a_timeout(journal):
    await journal.record_screening_attempt(ALERT, NAME, 1)
    await journal.save_screening_result(ALERT, attempt(1), answer())

    with pytest.raises(JournalCorrupt, match="once"):
        await journal.save_screening_result(ALERT, attempt(1), None)
