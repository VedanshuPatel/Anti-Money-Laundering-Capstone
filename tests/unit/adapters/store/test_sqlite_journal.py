"""What the journal on disk adds to the shared suite: it outlives a stop, and one process owns it (ADR 0004)."""

import asyncio
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import JournalCorrupt, RunMismatch, SeenStatus, Step
from tests.contract.suites.samples import RUN, alert_row, answer, attempt, draft

ALERT = "ALR-W001"
NAME = "corran mills"
ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture
def path(tmp_path):
    return tmp_path / "journal.sqlite"


def _open(path, clock=None):
    return open_journal(path, clock=clock or FakeClock())


def _change(path, statement):
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(statement)


def _rows(path, query):
    with closing(sqlite3.connect(path)) as database:
        return database.execute(query).fetchall()


async def _save_flow(path):
    async with _open(path) as journal:
        await journal.open_run(RUN)
        await journal.save_step(ALERT, Step.FLOW, {"n": 1}, {"nodes": [1]})


# ---------- after a restart ----------
async def test_journal_reopened_still_refuses_another_service_url(path):
    async with _open(path) as journal:
        await journal.open_run(RUN)

    async with _open(path) as journal:
        with pytest.raises(RunMismatch):
            await journal.open_run(RUN.model_copy(update={"service_url": "http://10.0.0.9:8765"}))


async def test_journal_reopened_still_knows_an_alert_it_saw(path):
    async with _open(path) as journal:
        await journal.record_seen(alert_row())

    async with _open(path) as journal:
        assert await journal.record_seen(alert_row()) is SeenStatus.UNCHANGED


async def test_journal_reopened_returns_the_saved_step_with_its_graph(path):
    await _save_flow(path)

    async with _open(path) as journal:
        progress = await journal.load_progress(ALERT)

    assert (progress.last_step, progress.findings, progress.graph_snapshot) == (
        Step.FLOW,
        {Step.FLOW: {"n": 1}},
        {"nodes": [1]},
    )


async def test_journal_reopened_keeps_the_screening_attempts_used(path):
    async with _open(path) as journal:
        await journal.record_screening_attempt(ALERT, NAME, 2)

    async with _open(path) as journal:
        assert await journal.screening_attempts(ALERT, NAME) == 2


async def test_journal_reopened_returns_the_screening_answer_unchanged(path):
    async with _open(path) as journal:
        await journal.record_screening_attempt(ALERT, NAME, 1)
        await journal.save_screening_result(ALERT, attempt(1), answer())

    async with _open(path) as journal:
        assert await journal.load_screening_results(ALERT, NAME) == ((attempt(1),), answer())


async def test_journal_reopened_still_has_a_draft_whose_post_started(path):
    async with _open(path) as journal:
        await journal.mark_post_started(ALERT, draft(), "hash-1")

    async with _open(path) as journal:
        assert await journal.posted_drafts() == (draft(),)


async def test_journal_reopened_still_holds_an_alert_for_the_operator(path):
    async with _open(path) as journal:
        await journal.record_seen(alert_row())
        await journal.hold_for_operator(ALERT, "post_unconfirmed")

    async with _open(path) as journal:
        assert await journal.unfinished_alerts() == ()


# ---------- a saved step ----------
async def test_save_step_that_fails_on_the_graph_saves_no_findings_either(path):
    async with _open(path) as journal:
        with pytest.raises(TypeError):
            await journal.save_step(ALERT, Step.FLOW, {"n": 1}, object())

        assert (await journal.load_progress(ALERT)).last_step is None


async def test_save_step_again_replaces_its_findings(path):
    async with _open(path) as journal:
        await journal.save_step(ALERT, Step.FLOW, {"n": 1}, {})
        await journal.save_step(ALERT, Step.FLOW, {"n": 2}, {})

        assert (await journal.load_progress(ALERT)).findings == {Step.FLOW: {"n": 2}}


# ---------- one writer ----------
async def test_journal_keeps_every_one_of_many_writes_made_at_once(path):
    async with _open(path) as journal:
        await asyncio.gather(*(journal.record_seen(alert_row(f"ALR-W{n:03}")) for n in range(50)))

        assert len(await journal.unfinished_alerts()) == 50


async def test_journal_still_works_after_a_refused_write(path):
    async with _open(path) as journal:
        with pytest.raises(JournalCorrupt):
            await journal.release_screening_attempt(ALERT, NAME, 1)
        await journal.record_screening_attempt(ALERT, NAME, 1)

        assert await journal.screening_attempts(ALERT, NAME) == 1


async def test_journal_finishes_a_write_whose_caller_was_cancelled(path):
    async with _open(path) as journal:
        write = asyncio.create_task(journal.record_screening_attempt(ALERT, NAME, 1))
        await asyncio.sleep(0)
        write.cancel()

    assert _rows(path, "SELECT n FROM screening_attempts") == [(1,)]


async def test_journal_already_open_is_refused_to_a_second_run(path):
    async with _open(path):
        with pytest.raises(JournalCorrupt, match="in use"):
            async with _open(path):
                pass


async def test_journal_used_after_it_is_closed_is_refused(path):
    async with _open(path) as journal:
        pass

    with pytest.raises(JournalCorrupt):
        await journal.unfinished_alerts()


# ---------- times and operator records ----------
async def test_mark_started_again_keeps_the_first_time(path):
    clock = FakeClock()
    first = clock.now()
    async with _open(path, clock) as journal:
        await journal.mark_started(ALERT)
        await clock.sleep(60)
        await journal.mark_started(ALERT)

    assert _rows(path, "SELECT at FROM marks WHERE mark = 'started'") == [(first.isoformat(),)]


async def test_record_exception_is_kept_for_the_operator(path):
    async with _open(path) as journal:
        await journal.record_exception(ALERT, "review_date_out_of_range", "Before 2025")

    assert _rows(path, "SELECT alert_id, kind, detail FROM exceptions") == [
        (ALERT, "review_date_out_of_range", "Before 2025")
    ]


async def test_save_receipt_keeps_the_review_id_with_the_hash(path):
    async with _open(path) as journal:
        await journal.save_receipt(ALERT, "rev_000000000001", "hash-1")

    assert _rows(path, "SELECT review_id, draft_hash FROM receipts") == [("rev_000000000001", "hash-1")]


# ---------- a damaged file ----------
async def test_journal_file_that_is_not_a_database_is_refused(path):
    path.write_text("not a database, and long enough to have a header" * 10, encoding="utf-8")

    with pytest.raises(JournalCorrupt):
        async with _open(path):
            pass


async def test_journal_file_cut_short_is_refused(path):
    await _save_flow(path)
    path.write_bytes(path.read_bytes()[:-5000])

    with pytest.raises(JournalCorrupt):
        async with _open(path):
            pass


async def test_journal_file_with_one_damaged_page_is_refused(path):
    await _save_flow(path)
    path.write_bytes(path.read_bytes()[:-4096] + b"\xff" * 4096)

    with pytest.raises(JournalCorrupt):
        async with _open(path):
            pass


async def test_journal_file_from_another_layout_is_refused(path):
    await _save_flow(path)
    _change(path, "PRAGMA user_version = 99")

    with pytest.raises(JournalCorrupt):
        async with _open(path):
            pass


@pytest.mark.parametrize("findings", ["{", "[1"], ids=["cut-object", "cut-list"])
async def test_load_progress_with_unreadable_findings_is_refused(path, findings):
    await _save_flow(path)
    _change(path, f"UPDATE steps SET findings = '{findings}'")

    async with _open(path) as journal:
        with pytest.raises(JournalCorrupt):
            await journal.load_progress(ALERT)


# ---------- a real crash (slow) ----------
CRASH = """
import asyncio, os, sys
from pathlib import Path
from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.store.sqlite_journal import open_journal

async def main():
    async with open_journal(Path(sys.argv[1]), clock=FakeClock()) as journal:
        await journal.record_screening_attempt("ALR-W001", "corran mills", 1)
        os._exit(7)

asyncio.run(main())
"""


@pytest.mark.slow
async def test_real_journal_of_a_killed_process_keeps_every_finished_write(path):
    subprocess.run([sys.executable, "-c", CRASH, str(path)], cwd=ROOT, check=False, timeout=30)

    async with _open(path) as journal:
        assert await journal.screening_attempts(ALERT, NAME) == 1


# ---------- the times of a run (plan §9.3) ----------
async def test_run_state_after_a_restart_has_the_time_of_each_first_mark(path):
    clock = FakeClock()
    async with _open(path, clock) as journal:
        await journal.record_seen(alert_row())
        clock.advance(60)
        await journal.mark_started(ALERT)
    async with _open(path, clock) as journal:
        clock.advance(600)
        await journal.mark_started(ALERT)
        await journal.mark_receipt_confirmed(ALERT)

        [alert] = (await journal.run_state()).alerts

    waited, worked = alert.started - alert.first_seen, alert.receipt_confirmed - alert.started
    assert (waited.total_seconds(), worked.total_seconds()) == (60, 600)


async def test_journal_closed_early_releases_the_file_only_once(path):
    async with _open(path) as journal:
        await journal.record_seen(alert_row())
        await journal.aclose()

    async with _open(path) as reopened:
        assert await reopened.seen_alerts() == (ALERT,)


async def test_journal_keeps_working_if_a_cancelled_write_was_invalid(path):
    async with _open(path) as journal:
        # Yield once so the refused release has entered the writer queue before cancellation.
        task = asyncio.create_task(journal.release_screening_attempt(ALERT, NAME, 1))
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

        await journal.record_screening_attempt(ALERT, NAME, 1)

        assert await journal.screening_attempts(ALERT, NAME) == 1


async def test_journal_reports_a_database_rollback_without_rolling_back_twice(path):
    async with _open(path):
        pass
    # A SQLite trigger can abort the whole transaction before the journal sees the failure.
    _change(path, "CREATE TRIGGER abort_run BEFORE INSERT ON run BEGIN SELECT RAISE(ROLLBACK, 'reject run'); END")

    async with _open(path) as journal:
        with pytest.raises(JournalCorrupt, match="IntegrityError"):
            await journal.open_run(RUN)
